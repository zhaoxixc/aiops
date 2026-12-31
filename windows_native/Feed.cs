using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal static class Rtf
    {
        // v3.0.57：RTF 颜色表按当前主题动态生成（颜色索引语义不变；切换主题时仅替换 \colortbl 即可让已有会话内容同步换色）。
        private static readonly string[] DefaultColors = new string[] {
            "23302b","6d7a75","087c40","e8f6ed","dee6e1","f3f6f5","a16207","ffffff",
            "18232d","e2ebf0","b93333","fef3c7","1c60a0","e8f1fd","fcebeb","eef3f0",
            "ccd9d3","405049","fff8ec","f7cf5b","e85d9e","f7f9f8","5c3d00","f2d7a7"
        };
        private static readonly string[] NightColors = new string[] {
            "e6edf3","8fa0ae","3fb950","17331f","2a3742","1b242c","e3b341","161d24",
            "0b1015","d7e2ec","ff7b72","2b2312","56d364","12281a","331416","1e2830",
            "3a4a57","c9d4de","241d10","d29922","f778ba","18212a","14100a","4a3a18"
        };
        // v3.0.58：四套主题的 24 个语义色槽保持彼此唯一（无重复色值）。
        // RichEdit 读取 / 合并 RTF 时会按首次使用顺序重排并去重颜色表，只有槽位色值唯一，
        // 切换主题时才能把已有会话的颜色表按「旧主题色 -> 新主题色」唯一映射回正确槽位（见 ReplaceThemeColors）。
        private static readonly string[] EyeColors = new string[] {
            "3f3524","7d6f56","7a5c2e","e6ead0","d9cfb4","eee4cc","7a5312","f6f0df",
            "ece2ca","3c3222","8f3522","f3e4bd","5c6c28","e4e8ce","f2dcd2","ede5d2",
            "c9bc99","554833","f7ecd2","c9a24a","a8452f","f4eedc","3a301f","ddc691"
        };
        private static readonly string[] InkColors = new string[] {
            "101010","555555","1c1c1c","ebebeb","cfcfcf","f0f0f0","242424","ffffff",
            "efefef","111111","1a1a1a","ececec","1d1d1d","eaeaea","e6e6e6","ededed",
            "a9a9a9","262626","f4f4f4","d0d0d0","575757","fefefe","121212","c4c4c4"
        };
        private static string[] ColorsForTheme(string name)
        {
            string n = Theme.Normalize(name);
            return n == "night" ? NightColors : (n == "eye" ? EyeColors : (n == "ink" ? InkColors : DefaultColors));
        }
        private static string cachedColorName = "", cachedColorTable = "";
        internal static string ColorTableFragment()
        {
            string name = Theme.Current ?? "default";
            if (cachedColorTable.Length > 0 && cachedColorName == name) return cachedColorTable;
            string[] colors = ColorsForTheme(name);
            var sb = new StringBuilder("{\\colortbl;");
            for (int i = 0; i < colors.Length; i++)
            {
                string hex = colors[i];
                int r = Convert.ToInt32(hex.Substring(0, 2), 16), g = Convert.ToInt32(hex.Substring(2, 2), 16), b = Convert.ToInt32(hex.Substring(4, 2), 16);
                sb.Append("\\red").Append(r.ToString(CultureInfo.InvariantCulture)).Append("\\green").Append(g.ToString(CultureInfo.InvariantCulture)).Append("\\blue").Append(b.ToString(CultureInfo.InvariantCulture)).Append(';');
            }
            sb.Append('}');
            cachedColorName = name; cachedColorTable = sb.ToString();
            return cachedColorTable;
        }
        private static string Header() { return @"{\rtf1\ansi\uc1\deff0{\fonttbl{\f0 Microsoft YaHei UI;}{\f1 Consolas;}}" + ColorTableFragment(); }
        // v3.0.58：RichEdit 会把颜色表按正文首次用色顺序重排 / 去重（不再保持 24 色固定索引），
        // 因此不能把固定顺序的新主题色表直接覆盖到已有 RTF 上；这里逐项解析现有 \\colortbl 颜色，
        // 按旧主题槽位 -> 新主题槽位的语义映射替换颜色值，保持条目顺序与正文中的 \\cfN / \\highlightN 引用不变。
        internal static string ReplaceThemeColors(string rtf, string oldTheme, string newTheme)
        {
            if (String.IsNullOrEmpty(rtf)) return rtf;
            if (String.Equals(Theme.Normalize(oldTheme), Theme.Normalize(newTheme), StringComparison.Ordinal)) return rtf;
            int start = rtf.IndexOf("{\\colortbl", StringComparison.OrdinalIgnoreCase);
            if (start < 0) return rtf;
            int depth = 0, end = -1;
            for (int i = start; i < rtf.Length; i++)
            {
                char ch = rtf[i];
                if (ch == '\\') { i++; continue; }
                if (ch == '{') depth++;
                else if (ch == '}') { depth--; if (depth == 0) { end = i + 1; break; } }
            }
            if (end < 0) return rtf;
            string[] oldColors = ColorsForTheme(oldTheme), newColors = ColorsForTheme(newTheme);
            var map = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 0; i < oldColors.Length && i < newColors.Length; i++) map[oldColors[i]] = newColors[i];
            // 控件默认前景色（段落标记等会写入 RTF 颜色表的额外条目）同步映射到新主题 Ink；槽位色值优先
            string oldInk = Theme.InkHex(oldTheme), newInk = Theme.InkHex(newTheme);
            if (!map.ContainsKey(oldInk) && !String.Equals(oldInk, newInk, StringComparison.OrdinalIgnoreCase)) map[oldInk] = newInk;
            string inner = rtf.Substring(start, end - start);
            var entries = new List<string>();
            foreach (Match m in Regex.Matches(inner, @"\\red(\d+)\s*\\green(\d+)\s*\\blue(\d+)\s*;"))
            {
                int r = Int32.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture);
                int g = Int32.Parse(m.Groups[2].Value, CultureInfo.InvariantCulture);
                int b = Int32.Parse(m.Groups[3].Value, CultureInfo.InvariantCulture);
                string hex = r.ToString("x2", CultureInfo.InvariantCulture) + g.ToString("x2", CultureInfo.InvariantCulture) + b.ToString("x2", CultureInfo.InvariantCulture);
                string mapped;
                if (!map.TryGetValue(hex, out mapped)) mapped = hex;
                int mr = Convert.ToInt32(mapped.Substring(0, 2), 16), mg = Convert.ToInt32(mapped.Substring(2, 2), 16), mb = Convert.ToInt32(mapped.Substring(4, 2), 16);
                entries.Add("\\red" + mr.ToString(CultureInfo.InvariantCulture) + "\\green" + mg.ToString(CultureInfo.InvariantCulture) + "\\blue" + mb.ToString(CultureInfo.InvariantCulture) + ";");
            }
            if (entries.Count == 0) return rtf;
            var sb = new StringBuilder("{\\colortbl;");
            for (int i = 0; i < entries.Count; i++) sb.Append(entries[i]);
            sb.Append('}');
            return rtf.Substring(0, start) + sb.ToString() + rtf.Substring(end);
        }
        internal static string Wrap(string content) { return Header() + @"\viewkind4\pard\f0\fs20\cf1 " + content + "}"; }
        internal static string Escape(string text)
        {
            var result = new StringBuilder(); foreach (char c in text ?? "")
            {
                switch (c) { case '\\': case '{': case '}': result.Append('\\').Append(c); break; case '\n': result.Append(@"\line "); break; case '\r': break; case '\t': result.Append(@"\tab "); break; default: if (c > 127) result.Append(@"\u").Append((short)c).Append('?'); else if (c >= ' ') result.Append(c); break; }
            }
            return result.ToString();
        }
        internal static string Paragraph(string text, int color = 1, bool bold = false, int size = 20, int background = 0)
        {
            return @"\pard\sa100\sb35\sl270\slmult1\f0\fs" + size + @"\cf" + color + (bold ? @"\b" : @"\b0") + @"\highlight" + background + " " + Escape(text) + @"\highlight0\b0\par ";
        }
        internal static string UserParagraph(string text,bool title=false)
        {
            return @"\pard\qr\li1200\ri50\sa105\sb55\sl280\slmult1\f0\fs20\cf"+(title?"3\\b":"1\\b0")+@"\highlight4  "+Escape(text)+@"  \highlight0\b0\par ";
        }
        internal static string UserMessage(string text)
        {
            return @"\pard\qr\li1200\ri50\sa130\sb70\sl285\slmult1\f0\fs20\cf1\b0\highlight4  " + Span("你", 3, true) + "  " + Escape(text) + @"  \highlight0\b0\par ";
        }
        internal static string Span(string text, int color, bool bold = false, int background = 0, bool underline = false)
        {
            var builder = new StringBuilder();
            builder.Append(@"{\cf").Append(color);
            if (background > 0) builder.Append(@"\highlight").Append(background);
            if (bold) builder.Append(@"\b");
            if (underline) builder.Append(@"\ul");
            builder.Append(' ').Append(Escape(text)).Append('}');
            return builder.ToString();
        }
        internal static string Para(string inline, int size = 20, int sa = 90, int sb = 40, int li = 0, int ri = 0, int background = 0, int line = 270)
        {
            return @"\pard\li" + li + @"\ri" + ri + @"\sa" + sa + @"\sb" + sb + @"\sl" + line + @"\slmult1\f0\fs" + size + @"\cf1\highlight" + background + @"\b0\ulnone " + (inline ?? "") + @"\highlight0\b0\ulnone\par ";
        }
        internal static string Chip(string text, int color = 3, int background = 4)
        {
            return Span("  " + text + "  ", color, true, background);
        }
        internal static string ActionStart(string text)
        {
            return @"\pard\li120\sa105\sb25\sl260\slmult1\f0\fs19\cf1\highlight0\b0\ulnone " + Chip(text) + " ";
        }
        internal static string ActionNext(string text, bool last = false)
        {
            return @"\pard\li120\sa105\sb25\sl260\slmult1\f0\fs19\cf1\highlight0\b0\ulnone  " + Chip(text) + (last ? @"\par " : " ");
        }
        internal static string ActionParagraph(string text, bool primary = true)
        {
            return Para(Chip(text, primary ? 3 : 1, primary ? 4 : 6), 19, 95, 30, 120);
        }
        internal static string ToolStatus(string label, string summary, bool ok, bool running)
        {
            string inline;
            if (running) inline = Span("·", 2, true) + " " + Span(label, 1, true) + "  " + Span("查询中…", 2);
            else if (ok) inline = Span("✓", 3, true) + " " + Span(label, 1, true) + "  " + Span("· " + summary, 2);
            else inline = Span("!", 11, true) + " " + Span(label, 11, true) + "  " + Span("· " + summary, 11, false, 12);
            return Para(inline, 19, 55, 28, 120, 120, 0, 260);
        }
        // v3.0.36 类 Codex 简洁输出：思考过程为普通浅灰文字行（粉色圆点 + 展开/收起），不再为每段加白色底纹；
        // 待确认方案保持琥珀浅底卡片行（亮黄「待确认」徽标 + 深色标题 + 右侧箭头），与 Tk / Web 保持一致。
        internal static string ReasoningTitle(bool live, int length, bool expanded)
        {
            return @"\pard\li0\ri0\sa55\sb40\sl270\slmult1\f0\fs19\cf2\highlight0\b0 " + Span("●", 21, true) + " " + Span((live ? "深度思考中" : "思考过程") + "（" + length + " 字）", 2) + "  " + Span(expanded ? "（收起）" : "（展开）", 2) + @"\par ";
        }
        internal static string ReasoningBody(string text)
        {
            return @"\pard\li220\ri140\sa85\sb0\sl280\slmult1\brdrl\brdrs\brdrw12\brdrcf17\brsp80\f0\fs18\cf2 " + Span(text, 2) + @"\par ";
        }
        // v3.0.36：流式正文直接排在对话背景上（与最终 Markdown 排版一致），不再使用逐段白色底纹。
        internal static string StreamCardStart()
        {
            return @"\pard\li0\ri0\sa115\sb15\sl310\slmult1\f0\fs20\cf18 ";
        }
        internal static string StreamCard(string text)
        {
            return Para(Span(text ?? "", 18), 20, 115, 15, 0, 0, 0, 310);
        }
        internal static string PreambleCard(string text)
        {
            return @"\pard\li200\ri140\sa85\sb30\sl275\slmult1\brdrl\brdrs\brdrw18\brdrcf3\brsp70\f0\fs18\cf2 " + Escape(text ?? "") + @"\b0\par ";
        }
        internal static string ErrorCard(string text)
        {
            return @"\pard\li160\ri140\sa90\sb55\sl285\slmult1\brdrl\brdrs\brdrw18\brdrcf11\brsp70\f0\fs19\cf11\b " + Escape(text ?? "") + @"\b0\par ";
        }
        internal static string CancelledCard(string text)
        {
            return @"\pard\li160\ri140\sa90\sb55\sl285\slmult1\brdrl\brdrs\brdrw18\brdrcf7\brsp70\f0\fs19\cf7\b " + Escape(text ?? "") + @"\b0\par ";
        }
        internal static string CardPara(string inline, int size = 20, int sa = 80, int sb = 45, int li = 140, int ri = 140, int background = 8, int line = 270)
        {
            return Para(inline, size, sa, sb, li, ri, background, line);
        }
        internal static string ProposalLine(string title)
        {
            return ProposalLine(title, 0);
        }
        internal static string ProposalLine(string title, int widthTwips)
        {
            string value = title ?? "";
            string prefix = "方案卡片 · 已生成修改方案 · ";
            string name = value.StartsWith("已生成修改方案：", StringComparison.Ordinal) ? value.Substring("已生成修改方案：".Length) : value;
            string right = "";
            if (widthTwips > 0)
            {
                int tab = Math.Max(2600, widthTwips - 160);
                right = @"\tqr\tx" + tab.ToString(CultureInfo.InvariantCulture) + @" \tab ";
            }
            else right = "   ";
            return @"\pard\li35\ri35\sa125\sb55\sl300\slmult1\f0\fs20\cf1\highlight19 " +
                @"{\cf23\highlight20\b  待确认  } \highlight19{\cf1\b  " + Escape(prefix + name) + @"  }" +
                right + @"{\cf7\b →}\highlight0\b0\par ";
        }
        internal static string Finding(string level, string title, string detail)
        {
            int color = level == "error" ? 11 : level == "warn" ? 7 : 3;
            string mark = level == "ok" ? "✓" : level == "error" ? "!" : "·";
            string value = Para(Span(mark, color, true) + " " + Span(title, color, true), 20, 55, 38);
            if (!String.IsNullOrEmpty(detail)) value += Para(Span(detail, 2), 18, 45, 0, 150, 0, 0, 260);
            return value;
        }
        internal static string EvidenceToggle(string label, bool expanded)
        {
            return Para(Span(label, 3, true) + "  " + Chip(expanded ? "收起" : "展开"), 19, 85, 55, 0);
        }
        internal static string EvidenceRow(string item, string value)
        {
            return Para(Span("· " + item + "：", 1, true) + Span(value, 2), 18, 36, 6, 150, 0, 0, 255);
        }
        // v3.0.58 增补：消息类型标签（工具步骤 / 证据卡片 / 助手回答 等）与工具证据卡片
        internal static string TypeChip(string label, int fg = 2, int bg = 6)
        {
            return Para(Chip(label ?? "", fg, bg), 17, 28, 22, 120, 120, 0, 250);
        }
        internal static string EvidenceCard(string title, bool ok, string summary, List<Dictionary<string, object>> items)
        {
            var sb = new StringBuilder();
            sb.Append(Para(Chip("证据卡片", 13, 14) + " " + Span(String.IsNullOrEmpty(title) ? "工具实测" : title, 1, true) + "  " + Chip(ok ? "已完成" : "未通过", ok ? 3 : 11, ok ? 4 : 15), 19, 48, 52, 120, 120, 0, 265));
            if (!String.IsNullOrEmpty(summary)) sb.Append(Para(Span(summary, 2), 18, 38, 4, 140, 140, 0, 260));
            if (items != null)
            {
                int count = 0;
                foreach (var it in items)
                {
                    if (it == null) continue;
                    if (count >= 6) break;
                    sb.Append(EvidenceRow(J.Str(it, "item"), J.Str(it, "value")));
                    count++;
                }
            }
            return sb.ToString();
        }
        internal static string Inline(string text)
        {
            var output = new StringBuilder(); int pos = 0;
            string value = text ?? "";
            foreach (Match match in Regex.Matches(value, @"`([^`]+)`|\*\*([^*]+)\*\*|__([^_]+)__|~~([^~]+)~~|\[([^\]]+)\]\((https?://[^\s)]+)\)|(?<!\*)\*([^*\n]+)\*(?!\*)"))
            {
                output.Append(Escape(value.Substring(pos, match.Index - pos)));
                if (match.Groups[1].Success) output.Append(@"{\f1\cf18\highlight6 ").Append(Escape(match.Groups[1].Value)).Append('}');
                else if (match.Groups[2].Success) output.Append(@"{\b\cf1 ").Append(Escape(match.Groups[2].Value)).Append('}');
                else if (match.Groups[3].Success) output.Append(@"{\b\cf1 ").Append(Escape(match.Groups[3].Value)).Append('}');
                else if (match.Groups[4].Success) output.Append(@"{\strike ").Append(Escape(match.Groups[4].Value)).Append('}');
                else if (match.Groups[5].Success) output.Append(@"{\cf3\ul ").Append(Escape(match.Groups[5].Value + " (" + match.Groups[6].Value + ")")).Append('}');
                else if (match.Groups[7].Success) output.Append(@"{\i ").Append(Escape(match.Groups[7].Value)).Append('}');
                pos = match.Index + match.Length;
            }
            output.Append(Escape(value.Substring(pos))); return output.ToString();
        }
        private static bool TableSeparator(string line) { return Regex.IsMatch(line, @"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$"); }
        private static string[] TableCells(string line) { var values = line.Trim().Trim('|').Split('|'); for (int i = 0; i < values.Length; i++) values[i] = values[i].Trim(); return values; }
        private static int[] TableAligns(string separator, int columns)
        {
            string[] cells = TableCells(separator); int[] aligns = new int[columns];
            for (int i = 0; i < columns && i < cells.Length; i++)
            {
                string cell = cells[i].Trim();
                bool left = cell.StartsWith(":"), right = cell.EndsWith(":");
                aligns[i] = left && right ? 1 : right ? 2 : 0;
            }
            return aligns;
        }
        internal static List<MarkdownBlock> SplitMarkdown(string text)
        {
            var blocks = new List<MarkdownBlock>();
            var lines = (text ?? "").Replace("\r\n", "\n").Replace('\r', '\n').Split('\n');
            var pending = new StringBuilder(); int i = 0;
            Action flush = delegate { if (pending.Length > 0) { blocks.Add(new MarkdownBlock { Text = pending.ToString() }); pending.Length = 0; } };
            while (i < lines.Length)
            {
                string line = lines[i];
                if (line.TrimStart().StartsWith("```", StringComparison.Ordinal))
                {
                    flush();
                    string fence = line.TrimStart();
                    string language = fence.Length > 3 ? fence.Substring(3).Trim() : "";
                    i++;
                    var code = new StringBuilder();
                    while (i < lines.Length && !lines[i].TrimStart().StartsWith("```", StringComparison.Ordinal))
                    {
                        if (code.Length > 0) code.Append('\n');
                        code.Append(lines[i]); i++;
                    }
                    if (i < lines.Length) i++;
                    blocks.Add(new MarkdownBlock { Code = code.ToString(), Language = language });
                    continue;
                }
                if (i + 1 < lines.Length && line.Contains("|") && TableSeparator(lines[i + 1]))
                {
                    flush();
                    string[] headers = TableCells(line); int columns = headers.Length;
                    var table = new MarkdownTable { Headers = headers, Align = TableAligns(lines[i + 1], columns) };
                    i += 2;
                    while (i < lines.Length && lines[i].Contains("|") && !String.IsNullOrWhiteSpace(lines[i]))
                    {
                        string[] cells = TableCells(lines[i++]); string[] row = new string[columns];
                        for (int c = 0; c < columns; c++) row[c] = c < cells.Length ? cells[c] : "";
                        table.Rows.Add(row);
                    }
                    blocks.Add(new MarkdownBlock { Table = table }); continue;
                }
                if (pending.Length > 0) pending.Append('\n'); pending.Append(line); i++;
            }
            flush();
            return blocks;
        }
        internal static string TablePlaceholder(int heightTwips)
        {
            return @"\pard\li0\ri0\fi0\sb0\sa0\sl-" + Math.Max(20, heightTwips) + @"\slmult0\f0\fs2\par ";
        }
        private static bool StartsBlock(string[] lines, int i)
        {
            return Regex.IsMatch(lines[i], @"^\s*(```|#{1,6}\s|>|[-*+]\s|\d+[.)]\s|([-*_])\s*\2\s*\2)") || (i + 1 < lines.Length && lines[i].Contains("|") && TableSeparator(lines[i + 1]));
        }
        private static void TableRow(StringBuilder sb, string[] cells, int columns, int width, bool heading)
        {
            // Native RichEdit supports RTF tables；v3.0.36 简洁表样式：仅保留横向分隔线、表头浅灰底，去掉竖向网格线与正文底色。
            sb.Append(@"\trowd\trgaph110\trleft0\trrh300");
            for (int i = 0; i < columns; i++) sb.Append(@"\clbrdrt\brdrs\brdrw8\brdrcf5\clbrdrb\brdrs\brdrw8\brdrcf5").Append(heading ? @"\clcbpat6" : "").Append(@"\cellx").Append((i + 1) * width / columns);
            for (int i = 0; i < columns; i++) sb.Append(@"\pard\intbl\f0\fs19\cf").Append(heading ? "2" : "18").Append(heading ? @"\b " : @"\b0 ").Append(i < cells.Length ? Inline(cells[i]) : "").Append(@"\cell ");
            sb.Append(@"\row\pard\b0 ");
        }
        internal static string Markdown(string text, int widthTwips)
        {
            return Markdown(text, widthTwips, false);
        }
        internal static string Markdown(string text, int widthTwips, bool card)
        {
            // v3.0.36：输出改为类 Codex 文档排版——直接在对话背景上排版，不再逐段铺白色底纹；
            // 标题加粗分级、列表悬挂缩进、引用左绿条、代码块浅灰底、表格仅横向分隔线。
            var sb = new StringBuilder(); var lines = (text ?? "").Replace("\r\n", "\n").Split('\n'); int i = 0;
            while (i < lines.Length)
            {
                string line = lines[i]; if (String.IsNullOrWhiteSpace(line)) { i++; continue; }
                if (line.TrimStart().StartsWith("```", StringComparison.Ordinal))
                {
                    var code = new StringBuilder(); i++; while (i < lines.Length && !lines[i].TrimStart().StartsWith("```", StringComparison.Ordinal)) { if (code.Length > 0) code.Append('\n'); code.Append(lines[i++]); }
                    if (i < lines.Length) i++;
                    sb.Append(@"\pard\sa110\sb70\li180\ri160\sl255\slmult1\f1\fs19\cf18\highlight6 ").Append(Escape(code.ToString())).Append(@"\highlight0\cf18\f0\par "); continue;
                }
                if (i + 1 < lines.Length && line.Contains("|") && TableSeparator(lines[i + 1]))
                {
                    string[] headers = TableCells(line); int columns = headers.Length; i += 2;
                    TableRow(sb, headers, columns, widthTwips, true);
                    while (i < lines.Length && lines[i].Contains("|") && !String.IsNullOrWhiteSpace(lines[i])) TableRow(sb, TableCells(lines[i++]), columns, widthTwips, false);
                    sb.Append(@"\pard\sa110\sb0\par "); continue;
                }
                var heading = Regex.Match(line, @"^(#{1,6})\s+(.*)$");
                if (heading.Success)
                {
                    int level = heading.Groups[1].Length;
                    int size = level == 1 ? 29 : level == 2 ? 26 : level == 3 ? 23 : 21;
                    sb.Append(@"\pard\li0\ri0\sb").Append(level <= 2 ? 210 : 140).Append(@"\sa").Append(level <= 2 ? 95 : 65)
                      .Append(@"\sl").Append(level <= 2 ? 310 : 290).Append(@"\slmult1\keepn\f0\fs").Append(size).Append(@"\cf1\b ")
                      .Append(Inline(heading.Groups[2].Value)).Append(@"\b0\par "); i++; continue;
                }
                var item = Regex.Match(line, @"^(\s*)([-*+]|\d+[.)])\s+(.*)$");
                if (item.Success)
                {
                    string indent = item.Groups[1].Value.Replace("\t", "  ");
                    int level = Math.Min(2, indent.Length / 2);
                    int li = 360 + level * 280;
                    string rawMarker = item.Groups[2].Value;
                    bool ordered = Char.IsDigit(rawMarker[0]);
                    string marker = rawMarker;
                    if (marker.Length == 1 && !ordered) marker = level == 0 ? "•" : "·";
                    string content = item.Groups[3].Value;
                    int markerColor = 2;
                    Match task = Regex.Match(content, @"^\[([ xX])\]\s+(.*)$");
                    if (task.Success) { bool done = task.Groups[1].Value.Trim().Length > 0; marker = done ? "✓" : "·"; markerColor = done ? 3 : 2; content = task.Groups[2].Value; ordered = false; }
                    int fi = ordered ? -240 : -180;
                    sb.Append(@"\pard\li").Append(li).Append(@"\fi").Append(fi).Append(@"\ri120\sa55\sb0\sl300\slmult1\f0\fs20\cf18 ")
                      .Append(Span(marker, markerColor, true)).Append("  ").Append(Inline(content)).Append(@"\par ");
                    i++; continue;
                }
                if (line.TrimStart().StartsWith(">"))
                {
                    var quote = new StringBuilder();
                    while (i < lines.Length && lines[i].TrimStart().StartsWith(">"))
                    {
                        string q = lines[i].TrimStart().Substring(1);
                        if (q.StartsWith(" ")) q = q.Substring(1);
                        if (quote.Length > 0) quote.Append(@"\line ");
                        quote.Append(Inline(q)); i++;
                    }
                    sb.Append(@"\pard\li250\ri140\sa100\sb40\sl295\slmult1\brdrl\brdrs\brdrw18\brdrcf3\brsp80\f0\fs20\cf2 ")
                      .Append(quote).Append(@"\par "); continue;
                }
                if (Regex.IsMatch(line, @"^\s*([-*_])\s*\1\s*\1\s*[-*_\s]*$")) { sb.Append(Para(Span("────────────────────────────────────", 17), 16, 115, 45, 0, 0, 0, 200)); i++; continue; }
                var paragraph = new StringBuilder(line); i++; while (i < lines.Length && !String.IsNullOrWhiteSpace(lines[i]) && !StartsBlock(lines, i)) paragraph.Append('\n').Append(lines[i++]);
                sb.Append(@"\pard\li0\ri0\sa115\sb15\sl310\slmult1\f0\fs20\cf18 ").Append(Inline(paragraph.ToString())).Append(@"\par ");
            }
            return sb.ToString();
        }
        internal static string DibPict(byte[] dib, int width, int height)
        {
            var hex = new StringBuilder(dib.Length * 2); foreach (byte value in dib) hex.Append(value.ToString("x2"));
            return @"\pard\li120\sa90\sb20\f0\fs20\cf1 {\pict\dibitmap0\picw" + width + @"\pich" + height + @"\picwgoal" + width * 15 + @"\pichgoal" + height * 15 + "\n" + hex + @"}\par ";
        }
    }

    internal sealed class FeedSection
    {
        internal int Start, Length;
        internal Action Click;
        internal FeedSection(int start) { Start = start; }
    }

    internal sealed class ChatFeed : RichTextBox
    {
        private const int EM_GETSCROLLPOS = 0x04dd, EM_SETSCROLLPOS = 0x04de, EM_GETRECT = 0x00b2;
        // v3.0.52：富文本滚动 / 重绘 / 滚动条拖动的完整消息集合（含非客户区滚动条消息与 EM_SCROLL）
        // v3.0.53：补充 RichEdit20W 平滑滚动定时器 WM_TIMER（滚轮 / 键盘平滑滚动的最后一帧只移动滚动位置、不再触发 WM_PAINT）
        private const int WM_PAINT = 0x000F, WM_SIZE = 0x0005, WM_SETREDRAW = 0x000B, WM_NCPAINT = 0x0085;
        private const int WM_VSCROLL = 0x0115, WM_HSCROLL = 0x0114, WM_MOUSEWHEEL = 0x020A, WM_MOUSEHWHEEL = 0x020E, WM_TIMER = 0x0113;
        private const int WM_KEYDOWN = 0x0100, WM_KEYUP = 0x0101;
        private const int WM_NCMOUSEMOVE = 0x00A0, WM_NCLBUTTONDOWN = 0x00A1, WM_NCLBUTTONUP = 0x00A2, WM_NCLBUTTONDBLCLK = 0x00A3, WM_NCMOUSELEAVE = 0x02A2;
        private const int WM_LBUTTONDOWN = 0x0201, WM_LBUTTONUP = 0x0202, WM_LBUTTONDBLCLK = 0x0203, WM_CAPTURECHANGED = 0x0215;
        private const int EM_SCROLL = 0x00B5, EM_LINESCROLL = 0x00B6, EM_SCROLLCARET = 0x00B7;
        [StructLayout(LayoutKind.Sequential)] private struct PointL { public int X, Y; }
        [StructLayout(LayoutKind.Sequential)] private struct RectL { public int Left, Top, Right, Bottom; }
        [DllImport("user32.dll")] private static extern IntPtr SendMessage(IntPtr hwnd, int msg, IntPtr wParam, ref PointL point);
        [DllImport("user32.dll")] private static extern IntPtr SendMessage(IntPtr hwnd, int msg, IntPtr wParam, ref RectL rect);
        [DllImport("user32.dll", EntryPoint = "SendMessageW")] private static extern IntPtr SendMessage(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam);
        private sealed class TableOverlay { internal int Slot; internal IFeedOverlayCard Card; }
        private readonly List<FeedSection> sections = new List<FeedSection>();
        private readonly List<TableOverlay> overlays = new List<TableOverlay>();
        private Control overlayHost;
        private Action overlaysChanged;
        private bool large;
        private bool overlayDirty = true, positioningOverlays;
        private int redrawDepth;
        private int lastScrollX = Int32.MinValue, lastScrollY = Int32.MinValue, lastLeft = Int32.MinValue, lastWidth = -1, lastHeight = -1, lastZoomKey = Int32.MinValue;
        private bool lastOverlayShow;
        internal ChatFeed()
        {
            Dock = DockStyle.Fill; BorderStyle = BorderStyle.None; BackColor = Theme.Background; ForeColor = Theme.Ink; Font = new Font("Microsoft YaHei UI", 10F);
            ReadOnly = true; DetectUrls = true; WordWrap = true; ScrollBars = RichTextBoxScrollBars.Vertical; HideSelection = false;
            LinkClicked += delegate(object sender, LinkClickedEventArgs e) { Uri uri; if (Uri.TryCreate(e.LinkText, UriKind.Absolute, out uri) && (uri.Scheme == "http" || uri.Scheme == "https")) try { Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true }); } catch { } };
            MouseClick += delegate(object sender, MouseEventArgs e)
            {
                if (e.Button != MouseButtons.Left || SelectionLength > 0) return;
                int index = GetCharIndexFromPosition(e.Location); foreach (var section in sections) if (section.Click != null && index >= section.Start && index < section.Start + section.Length) { section.Click(); break; }
            };
            MouseMove += delegate(object sender, MouseEventArgs e) { Cursor = ClickableAt(e.Location) ? Cursors.Hand : Cursors.IBeam; };
            MouseLeave += delegate { Cursor = Cursors.IBeam; };
            var menu = new ContextMenuStrip(); menu.Items.Add("复制", null, delegate { Copy(); }); menu.Items.Add("全选", null, delegate { SelectAll(); }); ContextMenuStrip = menu;
        }
        internal void AttachOverlayHost(Control host, Action changed = null)
        {
            overlayHost = host; overlaysChanged = changed;
            if (overlayHost != null) foreach (var overlay in overlays) if (overlay.Card != null && overlay.Card.View.Parent == null) overlayHost.Controls.Add(overlay.Card.View);
            overlayDirty = true;
            PositionOverlays();
            RaiseOverlays();
        }
        // v3.0.48：WinForms 的 Controls.Add 会把新控件放到 z-order 末尾（正文控件之后），RichTextBox 背景不透明，
        // 导致表格 / 代码卡片预留了占位高度却被正文遮住，显示为大片空白。每次挂载或新增叠加卡片后把卡片提到正文之上，
        // 再通过 overlaysChanged 回调把「回到底部」按钮放到最上层（卡片之间不重叠，顺序不影响显示）。
        private void RaiseOverlays()
        {
            if (overlayHost != null)
            {
                foreach (var overlay in overlays)
                {
                    Control view = overlay.Card == null ? null : overlay.Card.View;
                    if (view == null || view.Parent != overlayHost) continue;
                    try { view.BringToFront(); } catch { }
                }
            }
            if (overlaysChanged != null) overlaysChanged();
        }
        private bool ClickableAt(Point point)
        {
            return HasClickAt(GetCharIndexFromPosition(point));
        }
        internal bool HasClickAt(int index)
        {
            foreach (var section in sections)
                if (section.Click != null && index >= section.Start && index < section.Start + section.Length) return true;
            return false;
        }
        internal event Action ScrollChanged;
        private static bool IsScrollMessage(int msg)
        {
            // v3.0.53：WM_TIMER 覆盖 RichEdit20W 的平滑滚动（滚轮 / 键盘等）逐帧滚动路径，
            // 避免最后一帧只更新滚动位置、不触发 WM_PAINT 时叠加卡片停留在上一帧而压住正文或留下占位空白。
            return msg == WM_VSCROLL || msg == WM_HSCROLL || msg == WM_MOUSEWHEEL || msg == WM_MOUSEHWHEEL || msg == WM_TIMER
                || msg == WM_KEYDOWN || msg == WM_KEYUP || msg == EM_SCROLL || msg == EM_LINESCROLL || msg == EM_SCROLLCARET
                || msg == WM_NCMOUSEMOVE || msg == WM_NCLBUTTONDOWN || msg == WM_NCLBUTTONUP || msg == WM_NCLBUTTONDBLCLK || msg == WM_NCMOUSELEAVE
                || msg == WM_LBUTTONDOWN || msg == WM_LBUTTONUP || msg == WM_LBUTTONDBLCLK || msg == WM_CAPTURECHANGED;
        }
        protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); overlayDirty = true; PositionOverlays(); }
        protected override void WndProc(ref Message m)
        {
            // v3.0.52：RichEdit 每次真正绘制前先同步叠加卡片；即使滚动来自非客户区滚动条拖动等未逐一挂钩的路径，
            // 也不会出现正文与卡片错位叠加、表格占位区空白的问题。
            bool paintMoved = false;
            if (m.Msg == WM_PAINT && overlays.Count > 0) paintMoved = PositionOverlays();
            if ((m.Msg == WM_MOUSEWHEEL || m.Msg == WM_MOUSEHWHEEL) && ShowOverlayWheel(m.Msg, m.WParam, m.LParam))
            {
                m.Result = IntPtr.Zero; return;
            }
            base.WndProc(ref m);
            if (m.Msg == WM_SIZE) overlayDirty = true;
            if (IsScrollMessage(m.Msg)) NotifyScroll();
            else if ((m.Msg == WM_PAINT || m.Msg == WM_NCPAINT) && overlays.Count > 0)
            {
                bool moved = PositionOverlays() || paintMoved;
                if (moved)
                {
                    Action handler = ScrollChanged;
                    if (handler != null) handler();
                }
            }
        }
        private bool ShowOverlayWheel(int msg, IntPtr wParam, IntPtr lParam)
        {
            if (overlayHost == null || overlays.Count == 0) return false;
            bool horizontalKey = msg == 0x20E || (ModifierKeys & Keys.Shift) != 0;
            if (!horizontalKey) return false;
            long lp = lParam.ToInt64();
            var screen = new Point(unchecked((short)(lp & 0xFFFF)), unchecked((short)((lp >> 16) & 0xFFFF)));
            Point local = overlayHost.PointToClient(screen);
            foreach (var overlay in overlays)
            {
                IFeedOverlayCard card = overlay.Card;
                Control view = card == null ? null : card.View;
                if (view == null || !view.Visible || !card.Scrollable || !view.Bounds.Contains(local)) continue;
                int w = unchecked((int)wParam.ToInt64()), delta = (short)(w >> 16);
                if (msg == 0x20E) card.NudgeHorizontal(-delta); else card.NudgeHorizontal(delta);
                return true;
            }
            return false;
        }
        protected override void OnVisibleChanged(EventArgs e) { base.OnVisibleChanged(e); overlayDirty = true; PositionOverlays(); }
        protected override void Dispose(bool disposing) { if (disposing) ClearOverlays(); base.Dispose(disposing); }
        private void NotifyScroll() { PositionOverlays(); var handler = ScrollChanged; if (handler != null) handler(); }
        internal void SyncOverlays() { PositionOverlays(); }
        internal void ScrollToBottom() { Select(TextLength, 0); ScrollToCaret(); overlayDirty = true; NotifyScroll(); }
        // v3.0.57：主题切换后仅替换已有 RTF 的 \colortbl 颜色表，保留全部内容 / 格式 / 卡片叠加层，并同步会话文字颜色。
        // v3.0.58：记录当前内容实际使用的主题（RTF 颜色表语义），不再依赖全局上一次主题，避免隐藏 / 延迟创建的会话错配；
        // 同时规避 RichTextBox.ForeColor 赋值把整篇文本重设为单色的问题（必须先读取旧 RTF，再改颜色，最后回写映射后的 RTF）。
        private string contentTheme = Theme.Current;
        internal void RefreshThemeRtf(Color backColor, Color foreColor)
        {
            try
            {
                string target = Theme.Current;
                string rtf = Rtf;
                bool hasContent = !String.IsNullOrEmpty(rtf);
                string updated = hasContent ? WindowsAIAssistant.Native.Rtf.ReplaceThemeColors(rtf, contentTheme, target) : rtf;
                bool assign = false;
                if (BackColor.ToArgb() != backColor.ToArgb()) BackColor = backColor;
                if (ForeColor.ToArgb() != foreColor.ToArgb())
                {
                    ForeColor = foreColor;
                    if (hasContent) assign = true;
                }
                if (hasContent && !String.Equals(updated, rtf, StringComparison.Ordinal)) assign = true;
                contentTheme = target;
                if (!assign || !hasContent) return;
                int selStart = SelectionStart, selLen = SelectionLength;
                PointL scroll = new PointL(); bool hasScroll = IsHandleCreated;
                if (hasScroll) SendMessage(Handle, EM_GETSCROLLPOS, IntPtr.Zero, ref scroll);
                bool wasAtBottom = IsAtBottom;
                Rtf = updated;
                if (hasScroll)
                {
                    if (wasAtBottom) { Select(TextLength, 0); ScrollToCaret(); }
                    else
                    {
                        int start = Math.Max(0, Math.Min(TextLength, selStart));
                        Select(start, Math.Min(selLen, Math.Max(0, TextLength - start)));
                        SendMessage(Handle, EM_SETSCROLLPOS, IntPtr.Zero, ref scroll);
                    }
                }
                overlayDirty = true;
                Invalidate();
            }
            catch (Exception) { }
        }
        // v3.0.52：把一次富文本替换 / 滚动 / 卡片重排合并到同一帧绘制，避免流式输出与最终 Markdown 切换时中间状态闪烁。
        private void BeginFeedUpdate()
        {
            if (!IsHandleCreated) return;
            if (redrawDepth == 0) SendMessage(Handle, WM_SETREDRAW, IntPtr.Zero, IntPtr.Zero);
            redrawDepth++;
        }
        private void EndFeedUpdate()
        {
            if (redrawDepth <= 0) return;
            redrawDepth--;
            if (redrawDepth == 0 && IsHandleCreated && !IsDisposed)
            {
                SendMessage(Handle, WM_SETREDRAW, new IntPtr(1), IntPtr.Zero);
                Invalidate();
                Update();
            }
        }
        internal int OverlayViewCount { get { return overlays.Count; } }
        internal Control OverlayViewAt(int index)
        {
            return index < 0 || index >= overlays.Count || overlays[index].Card == null ? null : overlays[index].Card.View;
        }
        internal Point OverlayAnchorAt(int index)
        {
            if (index < 0 || index >= overlays.Count) return new Point(0, -20000);
            int slot = Math.Min(Math.Max(0, overlays[index].Slot), Math.Max(0, TextLength));
            try { if (IsHandleCreated) return GetPositionFromCharIndex(slot); } catch { }
            return new Point(0, -20000);
        }
        internal int TextWidthTwips { get { using(var graphics=CreateGraphics())return Math.Max(1400,(int)((ClientSize.Width-30)*1440/graphics.DpiX)); } }
        internal int ContentPixelWidth
        {
            get
            {
                if (IsHandleCreated)
                {
                    RectL rect = new RectL(); SendMessage(Handle, EM_GETRECT, IntPtr.Zero, ref rect);
                    int width = rect.Right - rect.Left; if (width > 20) return width;
                }
                return Math.Max(80, ClientSize.Width - 24);
            }
        }
        internal bool IsAtBottom { get { return TextLength < 1 || GetCharIndexFromPosition(new Point(2, Math.Max(0, Height - 5))) >= TextLength - 250; } }
        internal FeedSection Add(string fragment, Action click = null)
        {
            var part = new FeedSection(TextLength) { Click = click }; sections.Add(part); Replace(part, fragment); return part;
        }
        internal FeedSection AddMarkdown(string markdown, bool card = false)
        {
            var part = new FeedSection(TextLength); sections.Add(part); ReplaceMarkdown(part, markdown, card); return part;
        }
        private void ClearOverlays()
        {
            foreach (var overlay in overlays) DisposeOverlay(overlay);
            overlays.Clear();
            overlayDirty = true;
        }
        private void DisposeOverlay(TableOverlay overlay)
        {
            if (overlay == null || overlay.Card == null || overlay.Card.View == null) return;
            Control view = overlay.Card.View;
            if (overlayHost != null && view.Parent == overlayHost) overlayHost.Controls.Remove(view);
            view.Dispose();
        }
        private void RemoveOverlaysInRange(int start, int length)
        {
            if (length <= 0) return; int end = start + length;
            for (int i = overlays.Count - 1; i >= 0; i--) if (overlays[i].Slot >= start && overlays[i].Slot < end) { DisposeOverlay(overlays[i]); overlays.RemoveAt(i); }
        }
        private void ShiftOverlaysFrom(int index, int delta)
        {
            if (delta == 0) return;
            foreach (var overlay in overlays) if (overlay.Slot >= index) overlay.Slot += delta;
        }
        private bool PositionOverlays()
        {
            if (overlays.Count == 0 || positioningOverlays || overlayHost == null) return false;
            positioningOverlays = true;
            try
            {
                if (!IsHandleCreated)
                {
                    foreach (var overlay in overlays) { Control hidden = overlay.Card == null ? null : overlay.Card.View; if (hidden != null && hidden.Visible) hidden.Visible = false; }
                    overlayDirty = true;
                    return false;
                }
                PointL scroll = new PointL(); SendMessage(Handle, EM_GETSCROLLPOS, IntPtr.Zero, ref scroll);
                RectL rect = new RectL(); SendMessage(Handle, EM_GETRECT, IntPtr.Zero, ref rect);
                int left = 0, width = Math.Max(80, ClientSize.Width - 24);
                if (rect.Right > rect.Left) { left = rect.Left; width = Math.Max(40, rect.Right - rect.Left); }
                bool show = Visible && overlayHost.Visible;
                int heightKey = overlayHost.ClientSize.Height;
                int zoomKey = (int)Math.Round(ZoomFactor * 1000f);
                // 滚动位置、宽高、缩放与叠加集合都没变时直接复用上一帧位置，流式输出期间不再每个增量都遍历重排。
                if (!overlayDirty && scroll.X == lastScrollX && scroll.Y == lastScrollY && left == lastLeft
                    && width == lastWidth && heightKey == lastHeight && zoomKey == lastZoomKey && show == lastOverlayShow) return false;
                overlayDirty = false;
                lastScrollX = scroll.X; lastScrollY = scroll.Y; lastLeft = left; lastWidth = width; lastHeight = heightKey; lastZoomKey = zoomKey; lastOverlayShow = show;
                if (!show)
                {
                    foreach (var overlay in overlays) { Control hidden = overlay.Card == null ? null : overlay.Card.View; if (hidden != null && hidden.Visible) hidden.Visible = false; }
                    return true;
                }
                int baseX = Left + left, baseY = Top;
                float zoom = ZoomFactor;
                foreach (var overlay in overlays)
                {
                    IFeedOverlayCard card = overlay.Card; if (card == null || card.View == null) continue;
                    Control view = card.View;
                    Point point = new Point(0, -20000);
                    int index = Math.Min(Math.Max(0, overlay.Slot), Math.Max(0, TextLength));
                    try { point = GetPositionFromCharIndex(index); } catch { }
                    card.SetZoom(zoom);
                    int height = view.Height, top = baseY + point.Y;
                    bool onScreen = top + height > 0 && top < heightKey;
                    if (view.Parent == null) overlayHost.Controls.Add(view);
                    if (view.Left != baseX || view.Top != top || view.Width != width || view.Height != height)
                        view.SetBounds(baseX, top, width, height);
                    if (view.Visible != onScreen) view.Visible = onScreen;
                }
                return true;
            }
            finally { positioningOverlays = false; }
        }
        internal void Replace(FeedSection part, string fragment)
        {
            if (!sections.Contains(part)) return;
            BeginFeedUpdate();
            try
            {
                bool follow = IsAtBottom || TextLength == 0; int previousStart = SelectionStart, previousLength = SelectionLength;
                PointL scroll = new PointL(); if (!follow && IsHandleCreated) SendMessage(Handle, EM_GETSCROLLPOS, IntPtr.Zero, ref scroll);
                int before = TextLength, oldLength = part.Length, oldEnd = part.Start + oldLength;
                RemoveOverlaysInRange(part.Start, oldLength);
                Select(part.Start, oldLength); SelectedRtf = WindowsAIAssistant.Native.Rtf.Wrap(fragment);ClearUndo();
                contentTheme = Theme.Current;
                part.Length = Math.Max(0, TextLength - before + oldLength); int delta = part.Length - oldLength;
                int index = sections.IndexOf(part); for (int i = index + 1; i < sections.Count; i++) sections[i].Start += delta;
                ShiftOverlaysFrom(oldEnd, delta);
                if (follow) { Select(TextLength, 0); ScrollToCaret(); }
                else { if (previousStart >= oldEnd) previousStart += delta; Select(Math.Max(0, Math.Min(TextLength, previousStart)), Math.Min(previousLength, Math.Max(0, TextLength - previousStart))); if (IsHandleCreated) SendMessage(Handle, EM_SETSCROLLPOS, IntPtr.Zero, ref scroll); }
                overlayDirty = true;
                NotifyScroll();
            }
            finally { EndFeedUpdate(); }
        }
        internal void ReplaceMarkdown(FeedSection part, string markdown, bool asCard = false)
        {
            if (!sections.Contains(part)) return;
            List<MarkdownBlock> blocks = WindowsAIAssistant.Native.Rtf.SplitMarkdown(markdown);
            bool hasOverlay = false;
            foreach (var block in blocks) if (block.Table != null || block.Code != null) { hasOverlay = true; break; }
            if (!hasOverlay || overlayHost == null) { Replace(part, WindowsAIAssistant.Native.Rtf.Markdown(markdown, TextWidthTwips, asCard)); return; }
            int available = ContentPixelWidth; float dpi = 96f; try { using (var graphics = CreateGraphics()) dpi = graphics.DpiX; } catch { }
            float zoom = ZoomFactor;
            var fragments = new List<string>(); var cards = new List<IFeedOverlayCard>(); var isTable = new List<bool>();
            foreach (var block in blocks)
            {
                if (block.Table != null && block.Table.Headers != null && block.Table.Headers.Length > 0)
                {
                    var card = new TableCard(block.Table, BackColor, available, dpi, zoom, this);
                    fragments.Add(WindowsAIAssistant.Native.Rtf.TablePlaceholder(card.PlaceholderTwips(dpi)));
                    cards.Add(card); isTable.Add(true);
                }
                else if (block.Code != null)
                {
                    var card = new CodeCard(block.Code, block.Language, BackColor, available, dpi, zoom, this);
                    fragments.Add(WindowsAIAssistant.Native.Rtf.TablePlaceholder(card.PlaceholderTwips(dpi)));
                    cards.Add(card); isTable.Add(true);
                }
                else
                {
                    string text = block.Text ?? "";
                    if (String.IsNullOrWhiteSpace(text)) continue;
                    fragments.Add(WindowsAIAssistant.Native.Rtf.Markdown(text, TextWidthTwips, asCard));
                    cards.Add(null); isTable.Add(false);
                }
            }
            if (fragments.Count == 0) { Replace(part, ""); return; }
            BeginFeedUpdate();
            try
            {
                bool follow = IsAtBottom || TextLength == 0; int previousStart = SelectionStart, previousLength = SelectionLength;
                PointL scroll = new PointL(); if (!follow && IsHandleCreated) SendMessage(Handle, EM_GETSCROLLPOS, IntPtr.Zero, ref scroll);
                int before = TextLength, oldLength = part.Length, oldEnd = part.Start + oldLength;
                RemoveOverlaysInRange(part.Start, oldLength);
                int baseBefore = before - oldLength, inserted = 0;
                var pending = new List<TableOverlay>();
                for (int i = 0; i < fragments.Count; i++)
                {
                    int insertAt = part.Start + inserted;
                    if (i == 0) Select(part.Start, oldLength); else Select(insertAt, 0);
                    SelectedRtf = WindowsAIAssistant.Native.Rtf.Wrap(fragments[i]); ClearUndo();
                    contentTheme = Theme.Current;
                    inserted = TextLength - baseBefore;
                    if (isTable[i] && cards[i] != null) pending.Add(new TableOverlay { Slot = insertAt, Card = cards[i] });
                }
                part.Length = inserted; int delta = inserted - oldLength;
                int index = sections.IndexOf(part); for (int j = index + 1; j < sections.Count; j++) sections[j].Start += delta;
                ShiftOverlaysFrom(oldEnd, delta);
                foreach (var overlay in pending) { overlays.Add(overlay); if (overlayHost != null) overlayHost.Controls.Add(overlay.Card.View); }
                if (follow) { Select(TextLength, 0); ScrollToCaret(); }
                else
                {
                    if (previousStart >= oldEnd) previousStart += delta;
                    Select(Math.Max(0, Math.Min(TextLength, previousStart)), Math.Min(previousLength, Math.Max(0, TextLength - previousStart)));
                    if (IsHandleCreated) SendMessage(Handle, EM_SETSCROLLPOS, IntPtr.Zero, ref scroll);
                }
                overlayDirty = true;
                NotifyScroll();
                if (pending.Count > 0) RaiseOverlays();
            }
            finally { EndFeedUpdate(); }
        }
        internal void Extend(FeedSection part, string text, int color = 1, bool card = false)
        {
            if (String.IsNullOrEmpty(text) || !sections.Contains(part)) return;
            int insert = part.Start + part.Length; bool shiftsOverlays = false;
            foreach (var overlay in overlays) if (overlay.Slot >= insert) { shiftsOverlays = true; break; }
            bool batch = overlays.Count > 0;
            if (batch) BeginFeedUpdate();
            try
            {
                bool follow = IsAtBottom; int before = TextLength, previous = SelectionStart, previousLength=SelectionLength; PointL scroll = new PointL();
                if (!follow && IsHandleCreated) SendMessage(Handle, EM_GETSCROLLPOS, IntPtr.Zero, ref scroll);
                string cardStyle = card ? @"\li0\ri0\sa115\sb15\sl310\slmult1\cf18 " : "";
                string cardTail = card ? @"\cf1 " : "";
                Select(part.Start + part.Length, 0); SelectedRtf = WindowsAIAssistant.Native.Rtf.Wrap(cardStyle + @"\f0\fs20\cf" + color + " " + WindowsAIAssistant.Native.Rtf.Escape(text) + cardTail);ClearUndo();
                contentTheme = Theme.Current;
                int delta = TextLength - before; part.Length += delta; for (int i = sections.IndexOf(part) + 1; i < sections.Count; i++) sections[i].Start += delta;
                ShiftOverlaysFrom(insert, delta);
                if (shiftsOverlays) overlayDirty = true;
                if (follow&&previousLength==0) { Select(TextLength, 0); ScrollToCaret(); } else { if(previous>=insert)previous+=delta;int restored=Math.Max(0,Math.Min(TextLength,previous));Select(restored,Math.Min(previousLength,TextLength-restored)); if (IsHandleCreated&&!follow) SendMessage(Handle, EM_SETSCROLLPOS, IntPtr.Zero, ref scroll); }
                NotifyScroll();
            }
            finally { if (batch) EndFeedUpdate(); }
        }
        internal void ClearFeed()
        {
            BeginFeedUpdate();
            try { ClearOverlays(); sections.Clear(); Clear(); contentTheme = Theme.Current; overlayDirty = true; NotifyScroll(); }
            finally { EndFeedUpdate(); }
        }
        internal void SetLarge(bool value)
        {
            if (large == value) return; large = value;
            BeginFeedUpdate();
            try { ZoomFactor = value ? 1.2f : 1f; overlayDirty = true; NotifyScroll(); }
            finally { EndFeedUpdate(); }
        }
    }

    internal static class ImageFiles
    {
        internal static Bitmap Fit(string path, int maxWidth, int maxHeight)
        {
            Bitmap scaled=WicDecoder.Fit(path,maxWidth,maxHeight);if(scaled!=null)return scaled;
            using (Image image = Image.FromFile(path))
            {
                double scale = Math.Min(1.0, Math.Min((double)maxWidth / image.Width, (double)maxHeight / image.Height));
                int width = Math.Max(1, (int)Math.Round(image.Width * scale)), height = Math.Max(1, (int)Math.Round(image.Height * scale));
                var bitmap = new Bitmap(width, height, PixelFormat.Format32bppPArgb);
                using (Graphics g = Graphics.FromImage(bitmap)) { g.Clear(Color.Transparent); g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.DrawImage(image, 0, 0, width, height); }
                return bitmap;
            }
        }
        internal static string ThumbnailRtf(string path, int width = 320, int height = 180)
        {
            using (Bitmap bitmap = Fit(path, width, height))
            using (var rgb = new Bitmap(bitmap.Width, bitmap.Height, PixelFormat.Format24bppRgb))
            {
                using (var graphics = Graphics.FromImage(rgb)) { graphics.Clear(Color.White); graphics.DrawImageUnscaled(bitmap, 0, 0); }
                using (var memory = new MemoryStream())
                {
                    rgb.Save(memory, ImageFormat.Bmp);
                    byte[] all = memory.ToArray();
                    byte[] dib = new byte[Math.Max(0, all.Length - 14)];
                    Buffer.BlockCopy(all, 14, dib, 0, dib.Length);
                    return Rtf.DibPict(dib, rgb.Width, rgb.Height);
                }
            }
        }
    }
}
