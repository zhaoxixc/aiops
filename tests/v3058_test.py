"""v3.0.58 回归测试：主题切换后 AI 诊断与 SSH AI 执行输出局部颜色错乱根因修复（原生）。

覆盖：
- 版本号同步（native 3.0.58 / app 1.48，保留 v3.0.57 / v1.47 等历史文档）；
- 原生静态锚点：四套主题 24 个语义色槽均唯一（无重复 RGB），Rtf.ReplaceThemeColors 逐项解析现有
  \\colortbl 并按旧主题 -> 新主题映射（保持条目顺序、同步映射控件默认前景色条目），ChatFeed 记录内容
  实际主题 contentTheme，RefreshThemeRtf(backColor, foreColor) 先读取旧 RTF 再更新底色 / 前景色并回写，
  Recolor 对 ChatFeed 走专用路径不再直接修改 ForeColor；RegressionDialogs.cs 含真实 ChatFeed 四主题两轮回归；
- 行为探针（临时 C# 程序，csc + WinForms）：
  * 根因一：RichEdit 加载 24 色 RTF 后重排 / 去重颜色表，按 v3.0.57 固定 24 色顺序覆盖会把行内代码高亮
    错配到 night 第 2 槽（143,160,174）而非第 6 槽（27,36,44）；
  * 根因二：RichTextBox.ForeColor 赋值把整篇文本重设为单一颜色，行内代码前景从 64,80,73 变为 224 等；
  * 修复算法：用从 Feed.cs 解析出的四套真实调色板执行「读取旧 RTF -> 逐项映射 -> 改底色 / 前景色 -> 回写」，
    校验 default -> night -> eye -> ink 两轮循环（9 个状态）下行内代码与用户气泡的前景 / 高亮背景 RGB；
- 文档 / 版本 / C# 5 语法 / 禁用词 / 编码检查。

用法: python tests/v3058_test.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def missing(src, keys):
    return [k for k in keys if k not in src]


def palette_from(src, name):
    m = re.search(r"string\[\] " + re.escape(name) + r" = new string\[\] \{(.*?)\};", src, re.S)
    return re.findall(r'"([0-9a-fA-F]{6})"', m.group(1)) if m else []


def hex_rgb(hexv):
    return "{" + ",".join(str(int(hexv[i:i + 2], 16)) for i in (0, 2, 4)) + "}"


def csharp_array(values):
    return "new string[] { " + ", ".join('"%s"' % v for v in values) + " }"


PROBE_TEMPLATE = r'''using System;
using System.Collections.Generic;
using System.Drawing;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

class Probe
{
    static string[] DEF = __DEF__;
    static string[] NIGHT = __NIGHT__;
    static string[] EYE = __EYE__;
    static string[] INK = __INK__;

    static string[] Cols(string t) { return t == "night" ? NIGHT : t == "eye" ? EYE : t == "ink" ? INK : DEF; }
    static Color InkOf(string t) { return t == "night" ? Color.FromArgb(230, 237, 243) : t == "eye" ? Color.FromArgb(63, 53, 36) : t == "ink" ? Color.FromArgb(16, 16, 16) : Color.FromArgb(25, 42, 35); }
    static Color BackOf(string t) { return t == "night" ? Color.FromArgb(15, 20, 25) : t == "eye" ? Color.FromArgb(233, 226, 207) : t == "ink" ? Color.FromArgb(241, 241, 241) : Color.FromArgb(245, 248, 246); }
    static string HexOf(string t) { Color c = InkOf(t); return c.R.ToString("x2") + c.G.ToString("x2") + c.B.ToString("x2"); }

    static string Table(string[] colors)
    {
        StringBuilder sb = new StringBuilder("{\\colortbl;");
        for (int i = 0; i < colors.Length; i++)
        {
            string hex = colors[i];
            int r = Convert.ToInt32(hex.Substring(0, 2), 16), g = Convert.ToInt32(hex.Substring(2, 2), 16), b = Convert.ToInt32(hex.Substring(4, 2), 16);
            sb.Append("\\red").Append(r).Append("\\green").Append(g).Append("\\blue").Append(b).Append(';');
        }
        sb.Append('}');
        return sb.ToString();
    }
    static string Wrap(string fragment, string t)
    {
        return "{\\rtf1\\ansi\\uc1\\deff0{\\fonttbl{\\f0 Microsoft YaHei UI;}{\\f1 Consolas;}}" + Table(Cols(t)) + @"\viewkind4\pard\f0\fs20\cf1 " + fragment + "}";
    }
    static string Fragment()
    {
        return @"\pard\li0\ri0\sa115\sb15\sl310\slmult1\f0\fs20\cf18 before {\f1\cf18\highlight6 ITEXE_CODE_58} after\par "
            + @"\pard\qr\li1200\ri50\sa130\sb70\sl285\slmult1\f0\fs20\cf1\b0\highlight4  ITEXE_USER_58  \highlight0\b0\par ";
    }
    static int FindTableEnd(string rtf, out int start)
    {
        start = rtf.IndexOf("{\\colortbl", StringComparison.OrdinalIgnoreCase);
        if (start < 0) return -1;
        int depth = 0;
        for (int i = start; i < rtf.Length; i++)
        {
            char ch = rtf[i];
            if (ch == '\\') { i++; continue; }
            if (ch == '{') depth++;
            else if (ch == '}') { depth--; if (depth == 0) return i + 1; }
        }
        return -1;
    }
    static int CountColors(string rtf)
    {
        int start, end = FindTableEnd(rtf, out start);
        if (end < 0) return 0;
        int n = 0;
        foreach (Match m in Regex.Matches(rtf.Substring(start, end - start), @"\\red(\d+)\s*\\green(\d+)\s*\\blue(\d+)\s*;")) n++;
        return n;
    }
    // v3.0.57 的旧做法：直接用新主题固定 24 色顺序的颜色表整体替换（保留正文 \cf / \highlight 引用不变）。
    static string ReplaceFixed(string rtf, string newT)
    {
        int start, end = FindTableEnd(rtf, out start);
        if (end < 0) return rtf;
        return rtf.Substring(0, start) + Table(Cols(newT)) + rtf.Substring(end);
    }
    // v3.0.58 修复做法：逐项解析现有颜色表，按旧主题槽位 -> 新主题槽位映射颜色值（保留条目顺序与引用）。
    static string Replace(string rtf, string oldT, string newT)
    {
        int start, end = FindTableEnd(rtf, out start);
        if (start < 0 || end < 0) return rtf;
        string[] oc = Cols(oldT), nc = Cols(newT);
        var map = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < oc.Length; i++) map[oc[i]] = nc[i];
        string oh = HexOf(oldT), nh = HexOf(newT);
        if (!map.ContainsKey(oh) && oh != nh) map[oh] = nh;
        var entries = new List<string>();
        foreach (Match m in Regex.Matches(rtf.Substring(start, end - start), @"\\red(\d+)\s*\\green(\d+)\s*\\blue(\d+)\s*;"))
        {
            int r = Int32.Parse(m.Groups[1].Value), g = Int32.Parse(m.Groups[2].Value), b = Int32.Parse(m.Groups[3].Value);
            string hex = r.ToString("x2") + g.ToString("x2") + b.ToString("x2");
            string mapped;
            if (!map.TryGetValue(hex, out mapped)) mapped = hex;
            int mr = Convert.ToInt32(mapped.Substring(0, 2), 16), mg = Convert.ToInt32(mapped.Substring(2, 2), 16), mb = Convert.ToInt32(mapped.Substring(4, 2), 16);
            entries.Add("\\red" + mr + "\\green" + mg + "\\blue" + mb + ";");
        }
        if (entries.Count == 0) return rtf;
        var sb = new StringBuilder("{\\colortbl;");
        foreach (string e in entries) sb.Append(e);
        sb.Append('}');
        return rtf.Substring(0, start) + sb.ToString() + rtf.Substring(end);
    }
    static int[] ColorsAt(string rtf, string token)
    {
        int start, end = FindTableEnd(rtf, out start);
        if (start < 0 || end < 0) return new int[0];
        var colors = new List<int[]>();
        foreach (Match m in Regex.Matches(rtf.Substring(start, end - start), @"\\red(\d+)\s*\\green(\d+)\s*\\blue(\d+)\s*;"))
            colors.Add(new int[] { Int32.Parse(m.Groups[1].Value), Int32.Parse(m.Groups[2].Value), Int32.Parse(m.Groups[3].Value) });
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
                bool hasNum = k > numStart && Int32.TryParse(body.Substring(numStart, k - numStart), out num);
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
    static string Fmt(int[] rgb)
    {
        if (rgb == null || rgb.Length == 0) return "none";
        return String.Join(",", rgb);
    }
    static bool Match(int[] got, string fgHex, string hlHex)
    {
        if (got == null || got.Length != 6) return false;
        int fr = Convert.ToInt32(fgHex.Substring(0, 2), 16), fg = Convert.ToInt32(fgHex.Substring(2, 2), 16), fb = Convert.ToInt32(fgHex.Substring(4, 2), 16);
        int hr = Convert.ToInt32(hlHex.Substring(0, 2), 16), hg = Convert.ToInt32(hlHex.Substring(2, 2), 16), hb = Convert.ToInt32(hlHex.Substring(4, 2), 16);
        return got[0] == fr && got[1] == fg && got[2] == fb && got[3] == hr && got[4] == hg && got[5] == hb;
    }
    [STAThread]
    static void Main()
    {
        Console.OutputEncoding = Encoding.UTF8;
        bool ok = true;
        using (Form f = new Form())
        {
            f.ShowInTaskbar = false; f.FormBorderStyle = FormBorderStyle.None;
            f.StartPosition = FormStartPosition.Manual; f.Location = new Point(-4000, -4000);
            f.Size = new Size(760, 260); f.Opacity = 0.01;
            RichTextBox box = new RichTextBox();
            box.Dock = DockStyle.Fill; box.BorderStyle = BorderStyle.None;
            box.ReadOnly = true; box.DetectUrls = true; box.WordWrap = true;
            box.ScrollBars = RichTextBoxScrollBars.Vertical; box.HideSelection = false;
            box.BackColor = BackOf("default"); box.ForeColor = InkOf("default");
            box.Font = new Font("Microsoft YaHei UI", 10F);
            f.Controls.Add(box); f.Show(); Application.DoEvents();

            // 载入默认主题 24 色 RTF（经 SelectedRtf 粘贴，与 ChatFeed 实际插入路径一致）
            box.Select(0, 0); box.SelectedRtf = Wrap(Fragment(), "default"); Application.DoEvents();
            string r0 = box.Rtf;
            int tableCount = CountColors(r0);
            int[] code0 = ColorsAt(r0, "ITEXE_CODE_58");
            int[] user0 = ColorsAt(r0, "ITEXE_USER_58");
            bool reorder = tableCount > 0 && tableCount < 24 && Match(code0, DEF[17], DEF[5]) && Match(user0, DEF[0], DEF[3]);
            Console.WriteLine("FACT table_count=" + tableCount + " reorder=" + (tableCount < 24) + " default_code=" + Fmt(code0) + " default_user=" + Fmt(user0));
            ok = ok && reorder;

            // 根因一：按 v3.0.57 固定 24 色顺序换表，\highlight2 被错配到 night 第 2 槽 143,160,174
            box.Rtf = ReplaceFixed(r0, "night"); Application.DoEvents();
            int[] bad = ColorsAt(box.Rtf, "ITEXE_CODE_58");
            bool oldBug = bad.Length == 6 && bad[0] == 230 && bad[1] == 237 && bad[2] == 243 && bad[3] == 143 && bad[4] == 160 && bad[5] == 174;
            Console.WriteLine("FACT oldfixed_night_code=" + Fmt(bad) + " highlight_misaligned=" + oldBug);
            ok = ok && oldBug;

            // 复位默认主题内容，检验根因二：RichTextBox.ForeColor 赋值把整篇文本重设为单一颜色
            box.BackColor = BackOf("default"); box.ForeColor = InkOf("default");
            box.Rtf = Wrap(Fragment(), "default"); Application.DoEvents();
            int[] beforeFlat = ColorsAt(box.Rtf, "ITEXE_CODE_58");
            box.ForeColor = InkOf("night"); Application.DoEvents();
            int[] flat = ColorsAt(box.Rtf, "ITEXE_CODE_58");
            bool flatten = beforeFlat.Length == 6 && beforeFlat[0] == 64 && flat.Length == 6 && flat[0] == 230 && flat[1] == 237 && flat[2] == 243;
            Console.WriteLine("FACT forecolor_night_code=" + Fmt(flat) + " flattened=" + flatten);
            ok = ok && flatten;

            // 修复算法：读取旧 RTF -> 逐项映射 -> 改底色 / 前景色 -> 回写映射后的 RTF
            box.BackColor = BackOf("default"); box.ForeColor = InkOf("default");
            box.Rtf = Wrap(Fragment(), "default"); Application.DoEvents();
            string contentTheme = "default";
            string[] themes = { "default", "night", "eye", "ink", "default", "night", "eye", "ink", "default" };
            bool fixOk = true;
            for (int ti = 0; ti < themes.Length; ti++)
            {
                string t = themes[ti];
                if (ti > 0)
                {
                    string rtf = box.Rtf;
                    string updated = Replace(rtf, contentTheme, t);
                    Color nb = BackOf(t), nf = InkOf(t);
                    bool assign = false;
                    if (box.BackColor.ToArgb() != nb.ToArgb()) box.BackColor = nb;
                    if (box.ForeColor.ToArgb() != nf.ToArgb()) { box.ForeColor = nf; assign = true; }
                    if (updated != rtf) assign = true;
                    if (assign) box.Rtf = updated;
                    contentTheme = t;
                    Application.DoEvents();
                }
                string[] c = Cols(t);
                int[] code = ColorsAt(box.Rtf, "ITEXE_CODE_58");
                int[] user = ColorsAt(box.Rtf, "ITEXE_USER_58");
                bool pass = Match(code, c[17], c[5]) && Match(user, c[0], c[3]);
                if (!pass) fixOk = false;
                Console.WriteLine("FIX " + t + " #" + ti + " code=" + Fmt(code) + " user=" + Fmt(user) + " pass=" + pass);
            }
            ok = ok && fixOk;
            f.Close();
        }
        Console.WriteLine("ALL=" + ok);
    }
}
'''


def main():
    print("== 1. 版本号与文档记录 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.58.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.58 / app 1.48，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.58 / v1.48 主题切换颜色错乱根因修复，并保留 v3.0.57 / v1.47 历史记录",
          all(k in build_native for k in ("主题切换后 AI 诊断与 SSH AI 执行输出颜色错乱根因修复（v3.0.58",
                                          "ReplaceThemeColors(rtf, oldTheme, newTheme)", "v3058_test.py",
                                          "版本号同步更新为原生 v3.0.58、桌面版 v1.48",
                                          "四套主题会话适配、开发者信息版本号与 SSH 终端体验优化（v3.0.57",
                                          "原生 v3.0.57", "桌面版 v1.47"))
          and all(k in readme for k in ("v3.0.58", "Setup-3.0.58.exe", "v1.48", "主题切换后会话颜色错乱根因修复",
                                        "### v3.0.58 原生管理端安装版", "最新版为 v3.0.58",
                                        "### v3.0.57 原生管理端安装版（历史版本", "Setup-3.0.57.exe", "v1.47",
                                        "ReplaceThemeColors", "contentTheme", "ForeColor"))
          and all(k in usage_txt for k in ("Windows AI助手（v1.48 桌面版）使用说明", "v1.48 更新", "v3.0.58",
                                           "根因", "逐项解析", "v1.47 更新", "v3.0.57"))
          and "Handoff 文档：Windows AI助手 v3.0.58 / v1.48" in handoff
          and "TOTAL" in handoff
          and "v3.0.58" in handoff,
          "docs missing")

    print("== 2. 原生静态锚点与四套主题调色板唯一性 ==")
    feed_src = (ROOT / "windows_native" / "Feed.cs").read_text(encoding="utf-8")
    direct_src = (ROOT / "windows_native" / "DirectCards.cs").read_text(encoding="utf-8")
    reg_src = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")

    def_colors = palette_from(feed_src, "DefaultColors")
    night_colors = palette_from(feed_src, "NightColors")
    eye_colors = palette_from(feed_src, "EyeColors")
    ink_colors = palette_from(feed_src, "InkColors")
    expected_default = [
        "23302b", "6d7a75", "087c40", "e8f6ed", "dee6e1", "f3f6f5", "a16207", "ffffff",
        "18232d", "e2ebf0", "b93333", "fef3c7", "1c60a0", "e8f1fd", "fcebeb", "eef3f0",
        "ccd9d3", "405049", "fff8ec", "f7cf5b", "e85d9e", "f7f9f8", "5c3d00", "f2d7a7",
    ]
    dup_report = {}
    for name, arr in (("default", def_colors), ("night", night_colors), ("eye", eye_colors), ("ink", ink_colors)):
        lower = [c.lower() for c in arr]
        if len(lower) != 24 or len(set(lower)) != 24:
            dup_report[name] = [c for c in set(lower) if lower.count(c) > 1] or ("len=%d" % len(lower))
    check("四套主题 RTF 调色板各 24 个语义色槽且主题内无重复 RGB（保证旧主题色 -> 新主题色唯一映射）",
          not dup_report and def_colors == expected_default,
          str(dup_report) + " default_len=" + str(len(def_colors)))
    check("四套主题行内代码槽位（cf18 / highlight6）保持预期语义色：默认 405049/f3f6f5、黑夜 c9d4de/1b242c、护眼 554833/eee4cc、墨水 262626/f0f0f0",
          def_colors[17] == "405049" and def_colors[5] == "f3f6f5"
          and night_colors[17] == "c9d4de" and night_colors[5] == "1b242c"
          and eye_colors[17] == "554833" and eye_colors[5] == "eee4cc"
          and ink_colors[17] == "262626" and ink_colors[5] == "f0f0f0")

    feed_keys = (
        "private static readonly string[] DefaultColors",
        "private static readonly string[] NightColors", "private static readonly string[] EyeColors",
        "private static readonly string[] InkColors",
        "v3.0.58：四套主题的 24 个语义色槽保持彼此唯一",
        "private static string[] ColorsForTheme(string name)",
        "internal static string ReplaceThemeColors(string rtf, string oldTheme, string newTheme)",
        "String.Equals(Theme.Normalize(oldTheme), Theme.Normalize(newTheme), StringComparison.Ordinal)",
        "foreach (Match m in Regex.Matches(inner,",
        "if (!map.TryGetValue(hex, out mapped)) mapped = hex;",
        "string oldInk = Theme.InkHex(oldTheme), newInk = Theme.InkHex(newTheme);",
        "internal static string ColorTableFragment()",
        "private string contentTheme = Theme.Current;",
        "internal void RefreshThemeRtf(Color backColor, Color foreColor)",
        "string updated = hasContent ? WindowsAIAssistant.Native.Rtf.ReplaceThemeColors(rtf, contentTheme, target) : rtf;",
        "ForeColor = foreColor;",
        "Rtf = updated;",
    )
    check("原生 Feed.cs：ReplaceThemeColors 逐项解析现有颜色表按旧 -> 新映射并同步 Ink 条目；ChatFeed.contentTheme 记录内容主题，RefreshThemeRtf 先捕获旧 RTF 再改底色 / 前景色并回写",
          not missing(feed_src, feed_keys)
          and "ReplaceColorTable" not in feed_src
          and feed_src.index("string rtf = Rtf;") < feed_src.index("ForeColor = foreColor;")
          and feed_src.index("ForeColor = foreColor;") < feed_src.index("Rtf = updated;")
          and feed_src.count("contentTheme = Theme.Current;") >= 4,
          str(missing(feed_src, feed_keys)))

    direct_keys = (
        "internal static string InkHex(string name)",
        "ChatFeed feed = c as ChatFeed;",
        "if (map.Count > 0) feed.RefreshThemeRtf(MapColor(map, feed.BackColor), MapColor(map, feed.ForeColor));",
        "else if (map.Count > 0)",
    )
    check("原生 DirectCards.cs：Theme 提供 InkHex，Recolor 对 ChatFeed 走专用路径（不直接修改 ForeColor，按调色板映射底色 / 前景色后刷新 RTF），移除旧全局 PreviousName",
          not missing(direct_src, direct_keys)
          and "PreviousName" not in direct_src
          and "cf.RefreshThemeRtf()" not in direct_src
          and direct_src.index("ChatFeed feed = c as ChatFeed;") < direct_src.index("Color bc = c.BackColor;"),
          str(missing(direct_src, direct_keys)))

    reg_keys = (
        "private static int[] RtfTokenColorsForTest(ChatFeed feed, string token)",
        'probeFeed.AddMarkdown("前文 `ITEXE_CODE_58` 后文", false);',
        'probeFeed.Add(Rtf.UserMessage("ITEXE_USER_58"));',
        'string[] themes = new string[] { "default", "night", "eye", "ink", "default", "night", "eye", "ink", "default" };',
        'string compactNight = Rtf.ReplaceThemeColors(compactRtf, "default", "night");',
        "真实会话切换主题后行内代码颜色错位（",
        "真实会话切换主题后用户气泡颜色错位（",
        "int[][] expectedUser = new int[][]",
    )
    check("原生 RegressionDialogs.cs：新增 RichEdit 压缩颜色表解析辅助 + 紧凑 RTF 映射断言 + 真实 ChatFeed 连续两轮四主题切换的行内代码 / 用户气泡颜色回归",
          not missing(reg_src, reg_keys), str(missing(reg_src, reg_keys)))

    print("== 3. C# 行为探针（RichEdit 重排 / ForeColor 单色化 / 四主题两轮映射） ==")
    probe_src = (PROBE_TEMPLATE
                 .replace("__DEF__", csharp_array(def_colors))
                 .replace("__NIGHT__", csharp_array(night_colors))
                 .replace("__EYE__", csharp_array(eye_colors))
                 .replace("__INK__", csharp_array(ink_colors)))
    csc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(prefix="itexe_v3058_probe_") as folder:
        work = Path(folder)
        cs = work / "probe.cs"
        exe = work / "probe.exe"
        cs.write_text(probe_src, encoding="utf-8")
        rr = subprocess.run([str(csc), "/nologo", "/target:exe", "/out:" + str(exe),
                             "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", str(cs)],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        check("v3.0.58 行为探针编译通过（C# 5 / WinForms / csc）",
              rr.returncode == 0 and exe.exists(), rr.stdout.decode("utf-8", "replace")[:400])
        rr = subprocess.run([str(exe)], cwd=str(work), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        out = rr.stdout.decode("utf-8", "replace")
        rows = [ln.strip() for ln in out.splitlines() if ln.strip()]
        fact_lines = [ln for ln in rows if ln.startswith("FACT ")]
        fix_lines = [ln for ln in rows if ln.startswith("FIX ")]
        check("RichEdit 加载 24 色 RTF 后重排 / 去重颜色表；按 v3.0.57 固定 24 色顺序 night 表覆盖会把行内代码高亮错配到 143,160,174（根因一复现）",
              rr.returncode == 0
              and any("reorder=True" in ln and "default_code=64,80,73,243,246,245" in ln for ln in fact_lines)
              and any("FACT oldfixed_night_code=230,237,243,143,160,174 highlight_misaligned=True" in ln for ln in fact_lines),
              "\n".join(fact_lines) + "\n" + out[-400:])
        check("RichTextBox.ForeColor 赋值把整篇文本重设为单一颜色，行内代码前景从 64,80,73 被覆盖为 230,237,243（根因二复现）",
              any("FACT forecolor_night_code=230,237,243,243,246,245 flattened=True" in ln for ln in fact_lines),
              "\n".join(fact_lines))
        check("修复算法行为探针：从 Feed.cs 解析的真实四套调色板下 default->night->eye->ink 两轮 9 个状态，行内代码与用户气泡前景 / 高亮背景 RGB 全部正确",
              len(fix_lines) == 9 and all("pass=True" in ln for ln in fix_lines) and rows and rows[-1] == "ALL=True",
              "\n".join(fix_lines[-4:]) + "\n" + "\n".join(rows[-2:]))
        if not (rr.returncode == 0 and rows and rows[-1] == "ALL=True"):
            print(out)

    print("== 4. C# 5 语法约束 / 禁用词 / 文件编码 ==")
    changed_cs = {"Feed.cs": feed_src, "DirectCards.cs": direct_src, "RegressionDialogs.cs": reg_src}
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {}
    for name, src in changed_cs.items():
        hits = []
        for t in cs_tokens:
            if t == '$"':
                if any(('$"' in ln and '@"' not in ln) for ln in src.splitlines()):
                    hits.append(t)
            elif t in src:
                hits.append(t)
        if hits:
            bad_tokens[name] = hits
    check("v3.0.58 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）",
          not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "windows_native/Feed.cs", "windows_native/DirectCards.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3058_test.py", "tests/v3042_test.py", "tests/v3043_test.py", "tests/v3044_test.py",
        "tests/v3045_test.py", "tests/v3046_test.py", "tests/v3047_test.py", "tests/v3048_test.py",
        "tests/v3049_test.py", "tests/v3050_test.py", "tests/v3051_test.py", "tests/v3052_test.py",
        "tests/v3053_test.py", "tests/v3054_test.py", "tests/v3055_test.py", "tests/v3056_test.py",
        "tests/v3057_test.py", "tests/webview2_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.58.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.58 改动文件无禁用词与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）",
          not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.58.md")
    lf_files = [rel for rel in changed if rel not in crlf_docs + ("tools/build_native.py",)]
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in crlf_docs:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn or raw_bn.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("tools/build_native.py")
    check("v3.0.58 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.58 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
