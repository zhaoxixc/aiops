using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

namespace WindowsAIAssistant.Native
{
    internal sealed class RichRun
    {
        internal string Text = "";
        internal string ImageUri = "";
        internal bool Bold, Code;
        internal int Size; // v3.0.41：像素字号（0 = 默认 14px）
        internal string Color = "", Bg = "";
        internal bool IsImage { get { return ImageUri.Length > 0; } }
    }

    internal sealed class RichBlock
    {
        internal bool Code;
        internal string CodeText = "";
        internal List<RichRun> Runs = new List<RichRun>();
    }

    // v3.0.40：笔记富文本互转 —— 三端统一的富文本 HTML 片段（首行带 Prefix）与 WinForms RichTextBox RTF 互转。
    // v3.0.41：新增 font-size（像素，默认 14px 不写入 HTML）与 BuildImageRtfFragment（剪贴板图片粘贴）。
    // 统一格式：<p> 段落（<b> 加粗、<span style="color;background-color;font-size">、<br>、<img src="data:image/...;base64,...">）与
    // <pre><code> 代码块（编辑器内为 Consolas 字体行）。图片在 RichTextBox 内以 \pict\wmetafile8 保存，序列化时转回 PNG data URI。
    internal static class NotesRich
    {
        internal const string Prefix = "<!-- itexe-notes-rich:v1 -->";
        internal const int DefaultFontSize = 14;
        private const int InkR = 31, InkG = 45, InkB = 39;
        private const int CodeBgR = 243, CodeBgG = 246, CodeBgB = 244;
        private const int MaxImageWidth = 720;
        private static readonly HashSet<string> SkipDestinations = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "fonttbl", "colortbl", "stylesheet", "info", "listtable", "listoverridetable", "listname",
            "generator", "revtbl", "rsidtbl", "themedata", "colorschememapping", "latentstyles",
            "datastore", "panose", "falt", "fldinst", "bkmkstart", "bkmkend"
        };

        private sealed class HtmlFrame
        {
            internal string Kind = "";
            internal int BoldDelta;
            internal int PrevSize;
            internal string PrevColor = "", PrevBg = "";
        }

        private sealed class RtfState
        {
            internal int Font, ColorIdx, HighlightIdx;
            internal int FontSize = 21; // half-points（\fs21 = 10.5pt = 14px）
            internal bool Bold;
            internal RtfState Copy() { return new RtfState { Font = Font, ColorIdx = ColorIdx, HighlightIdx = HighlightIdx, FontSize = FontSize, Bold = Bold }; }
        }

        // ------------------------------------------------------------ 基础工具
        internal static string ColorHex(Color c)
        {
            return "#" + c.R.ToString("x2", CultureInfo.InvariantCulture) + c.G.ToString("x2", CultureInfo.InvariantCulture) + c.B.ToString("x2", CultureInfo.InvariantCulture);
        }

        private static bool TryParseHex(string raw, out Color color)
        {
            color = Color.Empty;
            string s = (raw ?? "").Trim().ToLowerInvariant();
            if (s.Length == 0) return false;
            if (s[0] == '#')
            {
                if (s.Length == 4) s = "#" + s[1] + s[1] + s[2] + s[2] + s[3] + s[3];
                if (s.Length != 7) return false;
                int r, g, b;
                if (!Int32.TryParse(s.Substring(1, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out r)) return false;
                if (!Int32.TryParse(s.Substring(3, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out g)) return false;
                if (!Int32.TryParse(s.Substring(5, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out b)) return false;
                color = Color.FromArgb(r, g, b);
                return true;
            }
            Match m = Regex.Match(s, @"^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)");
            if (m.Success)
            {
                color = Color.FromArgb(Clamp255(m.Groups[1].Value), Clamp255(m.Groups[2].Value), Clamp255(m.Groups[3].Value));
                return true;
            }
            Color named = Color.FromName(s);
            if (named.IsKnownColor)
            {
                color = Color.FromArgb(named.R, named.G, named.B);
                return true;
            }
            return false;
        }

        private static int Clamp255(string text)
        {
            int v;
            if (!Int32.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out v)) return 0;
            return Math.Max(0, Math.Min(255, v));
        }

        internal static string NormalizeHex(string raw)
        {
            Color c;
            return TryParseHex(raw, out c) ? ColorHex(c) : "";
        }

        // 把 font-size（如 18px / 13.5pt / 18）规范为 8~72 的整数像素；非法或越界返回 0。
        internal static int NormalizeFontSize(string raw)
        {
            string s = (raw ?? "").Trim().ToLowerInvariant();
            Match m = Regex.Match(s, @"^(\d+(?:\.\d+)?)\s*(px|pt)?\z");
            if (!m.Success) return 0;
            double num;
            if (!Double.TryParse(m.Groups[1].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out num)) return 0;
            if (m.Groups[2].Success && m.Groups[2].Value == "pt") num = num * 4.0 / 3.0;
            int px = (int)Math.Round(num, MidpointRounding.AwayFromZero);
            if (px < 8 || px > 72) return 0;
            return px;
        }

        private static bool IsDefaultInk(string hex) { return hex == "#1f2d27"; }
        private static bool IsWhite(Color c) { return c.R == 255 && c.G == 255 && c.B == 255; }

        internal static string EscapeHtml(string s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            var sb = new StringBuilder(s.Length + 16);
            foreach (char ch in s)
            {
                if (ch == '&') sb.Append("&amp;");
                else if (ch == '<') sb.Append("&lt;");
                else if (ch == '>') sb.Append("&gt;");
                else if (ch == '"') sb.Append("&quot;");
                else sb.Append(ch);
            }
            return sb.ToString();
        }

        private static string GetAttr(string attrs, string name)
        {
            if (string.IsNullOrEmpty(attrs)) return "";
            Match m = Regex.Match(attrs, @"(?:^|\s)" + Regex.Escape(name) + @"\s*=\s*(?:""([^""]*)""|'([^']*)'|([^\s>]+))", RegexOptions.IgnoreCase);
            if (!m.Success) return "";
            if (m.Groups[1].Success) return m.Groups[1].Value;
            if (m.Groups[2].Success) return m.Groups[2].Value;
            return m.Groups[3].Value;
        }

        // ------------------------------------------------------------ 统一格式 → 文档块
        internal static List<RichBlock> BlocksFromContent(string content)
        {
            var blocks = new List<RichBlock>();
            string text = content ?? "";
            string t = text.TrimStart('\ufeff', ' ', '\t', '\r', '\n');
            if (!t.StartsWith(Prefix, StringComparison.Ordinal))
            {
                string plain = text.Replace("\r\n", "\n").Replace("\r", "\n");
                if (plain.Length == 0) { blocks.Add(new RichBlock()); return blocks; }
                foreach (string line in plain.Split('\n'))
                {
                    var b = new RichBlock();
                    if (line.Length > 0) b.Runs.Add(new RichRun { Text = line });
                    blocks.Add(b);
                }
                return blocks;
            }
            string html = t.Substring(Prefix.Length).TrimStart('\r', '\n');
            HtmlReader reader = new HtmlReader();
            reader.Feed(html);
            blocks = reader.Result;
            if (blocks.Count == 0) blocks.Add(new RichBlock());
            return blocks;
        }

        private sealed class HtmlReader
        {
            private readonly List<RichBlock> blocks = new List<RichBlock>();
            private readonly List<RichRun> runs = new List<RichRun>();
            private readonly StringBuilder buf = new StringBuilder();
            private readonly Stack<HtmlFrame> stack = new Stack<HtmlFrame>();
            private readonly StringBuilder pre = new StringBuilder();
            private int bold;
            private int size;
            private string color = "", bg = "";
            private bool paraOpen, inPre;

            internal List<RichBlock> Result { get { FlushPara(); return blocks; } }

            private void FlushText()
            {
                if (buf.Length == 0) return;
                string s = buf.ToString();
                buf.Length = 0;
                runs.Add(new RichRun { Text = s, Bold = bold > 0, Color = color, Bg = bg, Size = size == DefaultFontSize ? 0 : size });
            }

            private void FlushPara()
            {
                FlushText();
                if (runs.Count == 1 && !runs[0].IsImage && runs[0].Text == "\n") runs.Clear(); // <p><br></p> 归一为空段落
                if (runs.Count > 0 || paraOpen)
                {
                    var b = new RichBlock();
                    b.Runs.AddRange(runs);
                    blocks.Add(b);
                }
                runs.Clear();
                paraOpen = false;
            }

            private void PopFrame(string kind)
            {
                while (stack.Count > 0)
                {
                    HtmlFrame f = stack.Pop();
                    bold = Math.Max(0, bold - f.BoldDelta);
                    if (f.Kind == "span") { color = f.PrevColor; bg = f.PrevBg; size = f.PrevSize; }
                    if (f.Kind == kind) break;
                }
            }

            private void AddText(string raw)
            {
                if (raw.Length == 0) return;
                if (inPre) { pre.Append(raw); return; }
                string decoded = WebUtility.HtmlDecode(raw);
                if (decoded.Length == 0) return;
                if (!paraOpen && runs.Count == 0 && buf.Length == 0 && decoded.Trim().Length == 0) return;
                buf.Append(decoded);
            }

            internal void Feed(string html)
            {
                int i = 0, n = html.Length;
                while (i < n)
                {
                    char ch = html[i];
                    if (ch != '<')
                    {
                        int lt = html.IndexOf('<', i);
                        if (lt < 0) lt = n;
                        AddText(html.Substring(i, lt - i));
                        i = lt;
                        continue;
                    }
                    int gt = html.IndexOf('>', i + 1);
                    if (gt < 0) break;
                    string raw = html.Substring(i + 1, gt - i - 1).Trim();
                    i = gt + 1;
                    if (raw.Length == 0) continue;
                    bool closing = raw[0] == '/';
                    if (closing) raw = raw.Substring(1).TrimStart();
                    if (raw.EndsWith("/", StringComparison.Ordinal)) raw = raw.Substring(0, raw.Length - 1).TrimEnd();
                    int sp = raw.IndexOfAny(new[] { ' ', '\t', '\r', '\n' });
                    string name = (sp >= 0 ? raw.Substring(0, sp) : raw).ToLowerInvariant();
                    string attrs = sp >= 0 ? raw.Substring(sp + 1) : "";

                    if (inPre)
                    {
                        if (name == "br") pre.Append('\n');
                        else if (name == "pre" && closing)
                        {
                            inPre = false;
                            string code = WebUtility.HtmlDecode(pre.ToString()).Replace("\r\n", "\n").Replace("\r", "\n").TrimEnd('\n');
                            pre.Length = 0;
                            blocks.Add(new RichBlock { Code = true, CodeText = code });
                        }
                        continue;
                    }
                    if (name == "pre" && !closing)
                    {
                        FlushPara();
                        inPre = true;
                        pre.Length = 0;
                        continue;
                    }
                    bool blockTag = name == "p" || name == "div" || name == "li" || name == "blockquote" || (name.Length == 2 && name[0] == 'h' && name[1] >= '1' && name[1] <= '6');
                    if (blockTag)
                    {
                        FlushPara();
                        if (!closing) paraOpen = true;
                        continue;
                    }
                    if (name == "b" || name == "strong")
                    {
                        FlushText();
                        if (closing) PopFrame("bold");
                        else { bold++; stack.Push(new HtmlFrame { Kind = "bold", BoldDelta = 1 }); }
                        continue;
                    }
                    if (name == "span" || name == "font")
                    {
                        FlushText();
                        if (closing) { PopFrame("span"); continue; }
                        var fr = new HtmlFrame { Kind = "span", PrevColor = color, PrevBg = bg, PrevSize = size };
                        if (name == "font")
                        {
                            string cv = GetAttr(attrs, "color");
                            if (cv.Length > 0) { string nh = NormalizeHex(cv); if (nh.Length > 0) color = nh; }
                        }
                        string style = GetAttr(attrs, "style");
                        if (style.Length > 0)
                        {
                            Match m = Regex.Match(style, @"(?:^|;)\s*color\s*:\s*([^;]+)", RegexOptions.IgnoreCase);
                            if (m.Success) { string nh = NormalizeHex(m.Groups[1].Value); if (nh.Length > 0) color = nh; }
                            m = Regex.Match(style, @"(?:^|;)\s*background(?:-color)?\s*:\s*([^;]+)", RegexOptions.IgnoreCase);
                            if (m.Success) { string nh = NormalizeHex(m.Groups[1].Value); if (nh.Length > 0) bg = nh; }
                            m = Regex.Match(style, @"(?:^|;)\s*font-size\s*:\s*([^;]+)", RegexOptions.IgnoreCase);
                            if (m.Success) { int ns = NormalizeFontSize(m.Groups[1].Value); if (ns > 0) size = ns; }
                            m = Regex.Match(style, @"(?:^|;)\s*font-weight\s*:\s*([^;]+)", RegexOptions.IgnoreCase);
                            if (m.Success)
                            {
                                string fw = m.Groups[1].Value.Trim().ToLowerInvariant();
                                int fwn;
                                if (fw == "bold" || (Int32.TryParse(fw, NumberStyles.Integer, CultureInfo.InvariantCulture, out fwn) && fwn >= 600))
                                {
                                    bold++;
                                    fr.BoldDelta = 1;
                                }
                            }
                        }
                        stack.Push(fr);
                        continue;
                    }
                    if (name == "br")
                    {
                        buf.Append('\n');
                        FlushText();
                        continue;
                    }
                    if (name == "img")
                    {
                        FlushText();
                        string src = WebUtility.HtmlDecode(GetAttr(attrs, "src"));
                        if (src.StartsWith("data:image/", StringComparison.OrdinalIgnoreCase) && src.IndexOf(";base64,", StringComparison.OrdinalIgnoreCase) > 0)
                        {
                            runs.Add(new RichRun { ImageUri = src });
                            paraOpen = true;
                        }
                        continue;
                    }
                }
            }
        }

        // ------------------------------------------------------------ 文档块 → RTF
        internal static string BuildEditorRtf(string content)
        {
            return BuildEditorRtf(content, false);
        }

        // v3.0.44：墨水主题下笔记编辑区强制黑白显示（忽略文字颜色 / 背景色，图片转灰度；代码块保留浅灰底）
        internal static string BuildEditorRtf(string content, bool ink)
        {
            return BuildRtf(BlocksFromContent(content), ink);
        }

        private static void WriteLE32(byte[] data, int offset, int value)
        {
            data[offset] = (byte)(value & 0xFF);
            data[offset + 1] = (byte)((value >> 8) & 0xFF);
            data[offset + 2] = (byte)((value >> 16) & 0xFF);
            data[offset + 3] = (byte)((value >> 24) & 0xFF);
        }

        private static byte[] DecodeDataUri(string uri, out string mime)
        {
            mime = "";
            if (string.IsNullOrEmpty(uri)) return null;
            int comma = uri.IndexOf(',');
            if (comma <= 0) return null;
            string head = uri.Substring(0, comma);
            int semi = head.IndexOf(';');
            int colon = head.IndexOf(':');
            if (semi <= 0 || colon < 0 || semi <= colon || head.Substring(semi).IndexOf("base64", StringComparison.OrdinalIgnoreCase) < 0) return null;
            mime = head.Substring(colon + 1, semi - colon - 1).Trim().ToLowerInvariant();
            if (!mime.StartsWith("image/", StringComparison.Ordinal)) return null;
            try { return Convert.FromBase64String(uri.Substring(comma + 1)); }
            catch (FormatException) { return null; }
        }

        private static bool TryMakeDib(string uri, out byte[] dib, out int w, out int h, out int gw, out int gh)
        {
            return TryMakeDib(uri, false, out dib, out w, out h, out gw, out gh);
        }

        private static bool TryMakeDib(string uri, bool gray, out byte[] dib, out int w, out int h, out int gw, out int gh)
        {
            dib = null; w = h = gw = gh = 0;
            string mime;
            byte[] bytes = DecodeDataUri(uri, out mime);
            if (bytes == null || bytes.Length == 0) return false;
            try
            {
                using (var ms = new MemoryStream(bytes))
                using (Image img = Image.FromStream(ms))
                {
                    w = img.Width; h = img.Height;
                    if (w <= 0 || h <= 0) return false;
                    gw = w; gh = h;
                    if (gw > MaxImageWidth)
                    {
                        gh = Math.Max(1, (int)Math.Round(h * (double)MaxImageWidth / w));
                        gw = MaxImageWidth;
                    }
                    int dw = gw, dh = gh;
                    using (var flat = new Bitmap(dw, dh, PixelFormat.Format24bppRgb))
                    {
                        using (var g = Graphics.FromImage(flat))
                        {
                            g.Clear(Color.White);
                            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                            if (gray)
                            {
                                var cm = new ColorMatrix(new float[][]
                                {
                                    new float[] { 0.299f, 0.299f, 0.299f, 0, 0 },
                                    new float[] { 0.587f, 0.587f, 0.587f, 0, 0 },
                                    new float[] { 0.114f, 0.114f, 0.114f, 0, 0 },
                                    new float[] { 0, 0, 0, 1, 0 },
                                    new float[] { 0, 0, 0, 0, 1 }
                                });
                                using (var attrs = new ImageAttributes())
                                {
                                    attrs.SetColorMatrix(cm);
                                    g.DrawImage(img, new Rectangle(0, 0, dw, dh), 0, 0, img.Width, img.Height, GraphicsUnit.Pixel, attrs);
                                }
                            }
                            else
                            {
                                g.DrawImage(img, 0, 0, dw, dh);
                            }
                        }
                        int stride = ((dw * 3 + 3) / 4) * 4;
                        int imgSize = stride * dh;
                        dib = new byte[40 + imgSize];
                        WriteLE32(dib, 0, 40);
                        WriteLE32(dib, 4, dw);
                        WriteLE32(dib, 8, dh);
                        dib[12] = 1;
                        WriteLE32(dib, 20, imgSize);
                        dib[14] = 24;
                        BitmapData bd = flat.LockBits(new Rectangle(0, 0, dw, dh), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
                        try
                        {
                            byte[] row = new byte[dw * 3];
                            long baseAddr = bd.Scan0.ToInt64();
                            for (int y = 0; y < dh; y++)
                            {
                                IntPtr p = new IntPtr(baseAddr + (long)(dh - 1 - y) * bd.Stride);
                                Marshal.Copy(p, row, 0, row.Length);
                                Buffer.BlockCopy(row, 0, dib, 40 + y * stride, row.Length);
                            }
                        }
                        finally { flat.UnlockBits(bd); }
                    }
                    return true;
                }
            }
            catch (Exception)
            {
                dib = null;
                return false;
            }
        }

        private static string HexString(byte[] data)
        {
            var sb = new StringBuilder(data.Length * 2);
            for (int i = 0; i < data.Length; i++) sb.Append(data[i].ToString("x2", CultureInfo.InvariantCulture));
            return sb.ToString();
        }

        private static void AppendRtfImage(StringBuilder sb, string dataUri)
        {
            AppendRtfImage(sb, dataUri, false);
        }

        private static void AppendRtfImage(StringBuilder sb, string dataUri, bool gray)
        {
            byte[] dib;
            int w, h, gw, gh;
            if (!TryMakeDib(dataUri, gray, out dib, out w, out h, out gw, out gh)) return;
            sb.Append("{\\pict\\dibitmap0\\picw").Append(w.ToString(CultureInfo.InvariantCulture));
            sb.Append("\\pich").Append(h.ToString(CultureInfo.InvariantCulture));
            sb.Append("\\picwgoal").Append((gw * 15).ToString(CultureInfo.InvariantCulture));
            sb.Append("\\pichgoal").Append((gh * 15).ToString(CultureInfo.InvariantCulture));
            sb.Append(' ');
            sb.Append(HexString(dib));
            sb.Append('}');
        }

        // v3.0.41：生成可直接赋给 RichTextBox.SelectedRtf 的图片片段（用于剪贴板图片粘贴）
        internal static string BuildImageRtfFragment(string dataUri)
        {
            var sb = new StringBuilder(1024);
            sb.Append("{\\rtf1\\ansi\\ansicpg936\\deff0{\\fonttbl{\\f0\\fnil\\fcharset0 Microsoft YaHei UI;}}\\viewkind4\\uc1\\pard\\lang2052\\f0\\fs21 ");
            int before = sb.Length;
            AppendRtfImage(sb, dataUri);
            if (sb.Length == before) return "";
            sb.Append('}');
            return sb.ToString();
        }

        private static void AppendRtfText(StringBuilder sb, string text)
        {
            foreach (char ch in text ?? "")
            {
                if (ch == '\\') sb.Append("\\\\");
                else if (ch == '{') sb.Append("\\{");
                else if (ch == '}') sb.Append("\\}");
                else if (ch == '\n') sb.Append("\\line ");
                else if (ch == '\r') { }
                else if (ch == '\t') sb.Append("\\tab ");
                else if (ch < 128) sb.Append(ch);
                else
                {
                    sb.Append("\\u");
                    sb.Append(((short)ch).ToString(CultureInfo.InvariantCulture));
                    sb.Append('?');
                }
            }
        }

        internal static string BuildRtf(List<RichBlock> sourceBlocks)
        {
            return BuildRtf(sourceBlocks, false);
        }

        internal static string BuildRtf(List<RichBlock> sourceBlocks, bool ink)
        {
            var blocks = sourceBlocks ?? new List<RichBlock>();
            if (blocks.Count == 0) blocks.Add(new RichBlock());

            var colorIndex = new Dictionary<string, int>();
            var colorList = new List<Color>();
            Func<Color, int> ensure = delegate(Color c)
            {
                string hex = ColorHex(c);
                int idx;
                if (colorIndex.TryGetValue(hex, out idx)) return idx;
                colorList.Add(c);
                idx = colorList.Count;
                colorIndex[hex] = idx;
                return idx;
            };
            // 墨水主题：文字强制纯黑 #111111、代码块浅灰底 #f0f0f0（与 Web / Tk 墨水主题一致）
            int inkIdx = ensure(ink ? Color.FromArgb(17, 17, 17) : Color.FromArgb(InkR, InkG, InkB));
            ensure(Color.White);
            int codeBgIdx = ensure(ink ? Color.FromArgb(240, 240, 240) : Color.FromArgb(CodeBgR, CodeBgG, CodeBgB));
            // v3.0.44：墨水主题不把原有文字颜色 / 背景色写入颜色表（强制黑白显示）
            if (!ink)
            {
                foreach (RichBlock b in blocks)
                {
                    if (b == null || b.Code) continue;
                    foreach (RichRun r in b.Runs)
                    {
                        if (r.IsImage) continue;
                        Color c;
                        if (TryParseHex(r.Color, out c)) ensure(c);
                        if (TryParseHex(r.Bg, out c)) ensure(c);
                    }
                }
            }

            var sb = new StringBuilder(4096);
            sb.Append("{\\rtf1\\ansi\\ansicpg936\\deff0\\deflang1033\\deflangfe2052{\\fonttbl{\\f0\\fnil\\fcharset0 Microsoft YaHei UI;}{\\f1\\fnil\\fcharset0 Consolas;}}{\\colortbl ;");
            foreach (Color c in colorList)
            {
                sb.Append("\\red").Append(c.R.ToString(CultureInfo.InvariantCulture));
                sb.Append("\\green").Append(c.G.ToString(CultureInfo.InvariantCulture));
                sb.Append("\\blue").Append(c.B.ToString(CultureInfo.InvariantCulture)).Append(';');
            }
            sb.Append("}\n\\viewkind4\\uc1\n");

            foreach (RichBlock block in blocks)
            {
                if (block != null && block.Code)
                {
                    string[] lines = (block.CodeText ?? "").Split('\n');
                    foreach (string line in lines)
                    {
                        sb.Append("\\pard\\lang2052\\f1\\fs19\\cf").Append(inkIdx.ToString(CultureInfo.InvariantCulture));
                        sb.Append("\\highlight").Append(codeBgIdx.ToString(CultureInfo.InvariantCulture)).Append("\\b0 ");
                        AppendRtfText(sb, line);
                        sb.Append("\\par\n");
                    }
                    continue;
                }
                sb.Append("\\pard\\lang2052\\f0\\fs21\\cf").Append(inkIdx.ToString(CultureInfo.InvariantCulture)).Append("\\highlight0\\b0 ");
                if (block != null)
                {
                    foreach (RichRun r in block.Runs)
                    {
                        if (r.IsImage)
                        {
                            AppendRtfImage(sb, r.ImageUri, ink);
                            continue;
                        }
                        if (string.IsNullOrEmpty(r.Text)) continue;
                        int ci = inkIdx, hi = 0;
                        Color tc;
                        if (!ink && TryParseHex(r.Color, out tc)) ci = ensure(tc);
                        Color bc;
                        if (!ink && TryParseHex(r.Bg, out bc) && !IsWhite(bc)) hi = ensure(bc);
                        int px = r.Size > 0 ? r.Size : DefaultFontSize;
                        int halfPoints = (int)Math.Round(px * 1.5, MidpointRounding.AwayFromZero);
                        sb.Append(r.Bold ? "\\b " : "\\b0 ");
                        sb.Append("\\fs").Append(halfPoints.ToString(CultureInfo.InvariantCulture));
                        sb.Append("\\cf").Append(ci.ToString(CultureInfo.InvariantCulture));
                        sb.Append("\\highlight").Append(hi.ToString(CultureInfo.InvariantCulture));
                        sb.Append(' ');
                        AppendRtfText(sb, r.Text);
                    }
                }
                sb.Append("\\par\n");
            }
            sb.Append('}');
            return sb.ToString();
        }

        // ------------------------------------------------------------ RTF → 文档块 → 统一格式
        internal static string SerializeRtf(string rtf)
        {
            RtfReader reader = new RtfReader(rtf ?? "");
            List<RichBlock> blocks = reader.Parse();
            return Prefix + "\n" + BlocksToHtml(blocks);
        }

        private static bool IsCodeBgColor(string raw)
        {
            if (String.IsNullOrEmpty(raw)) return false;
            Color c;
            if (!TryParseHex(raw, out c)) return false;
            // 默认主题代码底色 #f3f6f4；墨水主题代码底色 #f0f0f0（序列化时两者都按代码块识别，避免墨水主题保存丢失代码块）
            if (c.R == CodeBgR && c.G == CodeBgG && c.B == CodeBgB) return true;
            return c.R == 240 && c.G == 240 && c.B == 240;
        }

        private static bool IsCodeLine(RichBlock b)
        {
            if (b == null || b.Runs.Count == 0) return false;
            bool hasText = false;
            foreach (RichRun r in b.Runs)
            {
                if (r.IsImage) return false;
                if (r.Text.Length == 0) continue;
                // v3.0.40：Consolas 不含中文字形，RichTextBox 会把中文回退为默认字体，仅保留代码块底色 #f3f6f4；两者任一满足即视为代码行
                if (!r.Code && !IsCodeBgColor(r.Bg)) return false;
                hasText = true;
            }
            return hasText;
        }

        internal static string BlocksToHtml(List<RichBlock> blocks)
        {
            if (blocks == null) blocks = new List<RichBlock>();
            var sb = new StringBuilder();
            int i = 0;
            while (i < blocks.Count)
            {
                RichBlock b = blocks[i];
                if (IsCodeLine(b))
                {
                    var lines = new List<string>();
                    while (i < blocks.Count && IsCodeLine(blocks[i]))
                    {
                        var t = new StringBuilder();
                        foreach (RichRun r in blocks[i].Runs) if (!r.IsImage) t.Append(r.Text);
                        string lineText = t.ToString();
                        // v3.0.41：纯空白代码行（剪贴板/占位）统一序列化为空行
                        lines.Add(lineText.Trim().Length == 0 ? "" : lineText);
                        i++;
                    }
                    sb.Append("<pre><code>").Append(EscapeHtml(string.Join("\n", lines.ToArray()))).Append("</code></pre>");
                    continue;
                }
                sb.Append("<p>");
                var inner = new StringBuilder();
                if (b != null)
                {
                    foreach (RichRun r in b.Runs)
                    {
                        if (r.IsImage)
                        {
                            inner.Append("<img src=\"").Append(EscapeHtml(r.ImageUri)).Append("\">");
                            continue;
                        }
                        if (r.Text.Length == 0) continue;
                        string t = EscapeHtml(r.Text).Replace("\n", "<br>");
                        bool hasColor = r.Color.Length > 0 && !IsDefaultInk(r.Color);
                        bool hasBg = r.Bg.Length > 0;
                        bool hasSize = r.Size > 0 && r.Size != DefaultFontSize;
                        if (hasColor || hasBg || hasSize)
                        {
                            var style = new StringBuilder();
                            if (hasColor) style.Append("color:").Append(r.Color).Append(';');
                            if (hasBg) style.Append("background-color:").Append(r.Bg).Append(';');
                            if (hasSize) style.Append("font-size:").Append(r.Size.ToString(CultureInfo.InvariantCulture)).Append("px;");
                            t = "<span style=\"" + style.ToString() + "\">" + t + "</span>";
                        }
                        if (r.Bold) t = "<b>" + t + "</b>";
                        inner.Append(t);
                    }
                }
                if (inner.Length == 0) sb.Append("<br>");
                else sb.Append(inner.ToString());
                sb.Append("</p>");
                i++;
            }
            return sb.ToString();
        }

        private sealed class RtfReader
        {
            private readonly string rtf;
            private readonly List<RichBlock> blocks = new List<RichBlock>();
            private readonly List<RichRun> runs = new List<RichRun>();
            private readonly StringBuilder buf = new StringBuilder();
            private readonly List<byte> hexBytes = new List<byte>();
            private readonly Stack<RtfState> stack = new Stack<RtfState>();
            private readonly List<Color?> colors = new List<Color?>();
            private readonly Dictionary<int, bool> codeFonts = new Dictionary<int, bool>();
            private RtfState st = new RtfState();
            // v3.0.40：WinForms RichTextBox 加载自定义 RTF 后重新输出时会省略 \ansicpg 头，但 \'xx 仍是系统 ANSI 字节（中文系统为 CP936）
            // v3.0.58：文档初始 RTF 头固定为 \ansicpg936，RichTextBox 省略 \ansicpg 头时仍按 CP936 输出 \'xx；
            // 在英文系统（例如 GitHub 英文 Runner，Encoding.Default=CP1252）上不能按系统默认代码页解码，否则中文会变成乱码。
            private Encoding enc = Encoding.Default;
            private bool encExplicit;
            private int skipFallback, uc = 1;
            private static readonly Encoding StrictGbk = CreateStrictGbk();

            private static Encoding CreateStrictGbk()
            {
                try { return Encoding.GetEncoding(936, EncoderFallback.ExceptionFallback, DecoderFallback.ExceptionFallback); }
                catch (Exception) { return null; }
            }

            internal RtfReader(string rtf) { this.rtf = rtf ?? ""; }

            private void FlushHex()
            {
                if (hexBytes.Count == 0) return;
                byte[] data = hexBytes.ToArray();
                hexBytes.Clear();
                if (!encExplicit && StrictGbk != null)
                {
                    try { buf.Append(StrictGbk.GetString(data)); return; }
                    catch (DecoderFallbackException) { }
                }
                buf.Append(encExplicit ? enc.GetString(data) : Encoding.Default.GetString(data));
            }

            private void FlushText()
            {
                FlushHex();
                if (buf.Length == 0) return;
                string s = buf.ToString();
                buf.Length = 0;
                bool code;
                if (!codeFonts.TryGetValue(st.Font, out code)) code = false;
                string color = "", bg = "";
                Color? c = null;
                if (st.ColorIdx > 0 && st.ColorIdx < colors.Count) c = colors[st.ColorIdx];
                if (c.HasValue)
                {
                    color = ColorHex(c.Value);
                    if (IsDefaultInk(color)) color = "";
                }
                Color? h = null;
                if (st.HighlightIdx > 0 && st.HighlightIdx < colors.Count) h = colors[st.HighlightIdx];
                if (h.HasValue && !IsWhite(h.Value)) bg = ColorHex(h.Value);
                int hfs = st.FontSize > 0 ? st.FontSize : 21;
                int px = (int)Math.Round(hfs * 2.0 / 3.0, MidpointRounding.AwayFromZero);
                if (px < 8 || px > 72) px = DefaultFontSize;
                int size = px == DefaultFontSize ? 0 : px;
                if (runs.Count > 0)
                {
                    RichRun last = runs[runs.Count - 1];
                    if (!last.IsImage && last.Bold == st.Bold && last.Code == code && last.Color == color && last.Bg == bg && last.Size == size)
                    {
                        last.Text += s;
                        return;
                    }
                }
                runs.Add(new RichRun { Text = s, Bold = st.Bold, Code = code, Color = color, Bg = bg, Size = size });
            }

            private void EndParagraph()
            {
                FlushText();
                if (runs.Count == 0)
                {
                    // v3.0.41：空代码行（仅段落标记带 Consolas 或代码底色）补一个占位空格，序列化时归为空行并保留在 <pre> 内
                    bool code;
                    if (!codeFonts.TryGetValue(st.Font, out code)) code = false;
                    string emptyBg = "";
                    Color? eh = null;
                    if (st.HighlightIdx > 0 && st.HighlightIdx < colors.Count) eh = colors[st.HighlightIdx];
                    if (eh.HasValue && !IsWhite(eh.Value)) emptyBg = ColorHex(eh.Value);
                    if (code || IsCodeBgColor(emptyBg))
                        runs.Add(new RichRun { Text = " ", Code = code, Bg = emptyBg });
                }
                var b = new RichBlock();
                b.Runs.AddRange(runs);
                blocks.Add(b);
                runs.Clear();
            }

            private int MatchBrace(int start)
            {
                int depth = 0;
                for (int i = start; i < rtf.Length; i++)
                {
                    char c = rtf[i];
                    if (c == '\\') { i++; continue; }
                    if (c == '{') depth++;
                    else if (c == '}') { depth--; if (depth == 0) return i; }
                }
                return -1;
            }

            private bool IsPictGroup(int i)
            {
                return i + 5 < rtf.Length && rtf[i] == '{' && rtf[i + 1] == '\\' && string.Compare(rtf, i + 2, "pict", 0, 4, StringComparison.OrdinalIgnoreCase) == 0
                    && (i + 6 >= rtf.Length || rtf[i + 6] == '\\' || rtf[i + 6] == ' ' || rtf[i + 6] == '\r' || rtf[i + 6] == '\n' || rtf[i + 6] == '}');
            }

            private bool IsSkippedGroup(int i)
            {
                if (i + 1 >= rtf.Length || rtf[i + 1] != '\\') return false;
                int j = i + 2;
                if (j < rtf.Length && rtf[j] == '*') return true;
                int start = j;
                while (j < rtf.Length && char.IsLetter(rtf[j])) j++;
                if (j == start) return false;
                return SkipDestinations.Contains(rtf.Substring(start, j - start));
            }

            private void ReadHeader()
            {
                Match m = Regex.Match(rtf, @"\\ansicpg(\d+)");
                encExplicit = false;
                if (m.Success)
                {
                    int cp;
                    if (Int32.TryParse(m.Groups[1].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out cp))
                    {
                        try { enc = Encoding.GetEncoding(cp); encExplicit = true; }
                        catch (Exception) { enc = Encoding.Default; encExplicit = false; }
                    }
                }
                int fi = rtf.IndexOf("{\\fonttbl", StringComparison.OrdinalIgnoreCase);
                if (fi >= 0)
                {
                    int fe = MatchBrace(fi);
                    string group = fe > fi ? rtf.Substring(fi, fe - fi + 1) : "";
                    foreach (Match fm in Regex.Matches(group, @"\{\\f(\d+)([^{}]*)\}"))
                    {
                        int id;
                        if (!Int32.TryParse(fm.Groups[1].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out id)) continue;
                        codeFonts[id] = fm.Groups[2].Value.IndexOf("Consolas", StringComparison.OrdinalIgnoreCase) >= 0;
                    }
                }
                int ci = rtf.IndexOf("{\\colortbl", StringComparison.OrdinalIgnoreCase);
                if (ci >= 0)
                {
                    int ce = MatchBrace(ci);
                    string group = ce > ci ? rtf.Substring(ci, ce - ci + 1) : "";
                    group = group.TrimStart('{').TrimEnd('}');
                    int skipLen = "\\colortbl".Length;
                    if (group.Length >= skipLen) group = group.Substring(skipLen);
                    string[] parts = group.Split(';');
                    colors.Add(null); // index 0 = auto
                    for (int p = 1; p < parts.Length; p++)
                    {
                        string part = parts[p];
                        if (part.Trim().Length == 0) continue;
                        Match rm = Regex.Match(part, @"\\red(\d+)\s*\\green(\d+)\s*\\blue(\d+)", RegexOptions.IgnoreCase);
                        if (!rm.Success) { colors.Add(null); continue; }
                        int r, g, b;
                        Int32.TryParse(rm.Groups[1].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out r);
                        Int32.TryParse(rm.Groups[2].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out g);
                        Int32.TryParse(rm.Groups[3].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out b);
                        colors.Add(Color.FromArgb(Math.Max(0, Math.Min(255, r)), Math.Max(0, Math.Min(255, g)), Math.Max(0, Math.Min(255, b))));
                    }
                }
            }

            private static int HexVal(char c)
            {
                if (c >= '0' && c <= '9') return c - '0';
                if (c >= 'a' && c <= 'f') return c - 'a' + 10;
                if (c >= 'A' && c <= 'F') return c - 'A' + 10;
                return -1;
            }

            private static int ParseCtrlInt(string text, string word)
            {
                Match m = Regex.Match(text, @"\\" + word + @"(-?\d+)");
                int v;
                return m.Success && Int32.TryParse(m.Groups[1].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out v) ? v : 0;
            }

            private static string PictToDataUri(string group)
            {
                bool isWmf = group.IndexOf("\\wmetafile", StringComparison.OrdinalIgnoreCase) >= 0;
                bool isPng = group.IndexOf("\\pngblip", StringComparison.OrdinalIgnoreCase) >= 0;
                bool isJpeg = group.IndexOf("\\jpegblip", StringComparison.OrdinalIgnoreCase) >= 0;
                if (!isWmf && !isPng && !isJpeg) return null;
                var hex = new StringBuilder();
                int i = 1, n = group.Length - 1;
                while (i < n)
                {
                    char c = group[i];
                    if (c == '\\')
                    {
                        int j = i + 1;
                        while (j < group.Length && char.IsLetter(group[j])) j++;
                        if (j < group.Length && group[j] == '-') j++;
                        while (j < group.Length && group[j] >= '0' && group[j] <= '9') j++;
                        if (j < group.Length && group[j] == ' ') j++;
                        i = j;
                        continue;
                    }
                    if (HexVal(c) >= 0) hex.Append(c);
                    i++;
                }
                int len = (hex.Length / 2) * 2;
                if (len == 0) return null;
                byte[] data = new byte[len / 2];
                for (int k = 0; k < data.Length; k++)
                {
                    int hi = HexVal(hex[k * 2]), lo = HexVal(hex[k * 2 + 1]);
                    if (hi < 0 || lo < 0) return null;
                    data[k] = (byte)((hi << 4) | lo);
                }
                if (isPng) return "data:image/png;base64," + Convert.ToBase64String(data);
                if (isJpeg) return "data:image/jpeg;base64," + Convert.ToBase64String(data);
                try
                {
                    int gw = ParseCtrlInt(group, "picwgoal");
                    int gh = ParseCtrlInt(group, "pichgoal");
                    using (var ms = new MemoryStream(data))
                    using (var mf = new Metafile(ms))
                    {
                        int w = gw > 0 ? gw / 15 : mf.Width;
                        int h = gh > 0 ? gh / 15 : mf.Height;
                        if (w <= 0) w = Math.Max(1, mf.Width);
                        if (h <= 0) h = Math.Max(1, mf.Height);
                        if (w > 4000) w = 4000;
                        if (h > 4000) h = 4000;
                        // v3.0.42：RichTextBox 把剪贴板位图转成 \wmetafile8（实际为 EMF）保存，GDI+ 直接画到 w×h 时
                        // 右/下各 1 像素会落在闭合边界外变成白边；先按 (w+1)×(h+1) 渲染再裁回 w×h 可逐像素还原
                        using (var bmp = new Bitmap(w + 1, h + 1, PixelFormat.Format24bppRgb))
                        {
                            using (var g = Graphics.FromImage(bmp))
                            {
                                g.Clear(Color.White);
                                g.DrawImage(mf, 0, 0, w + 1, h + 1);
                            }
                            using (var cropped = bmp.Clone(new Rectangle(0, 0, w, h), PixelFormat.Format24bppRgb))
                            using (var outMs = new MemoryStream())
                            {
                                cropped.Save(outMs, ImageFormat.Png);
                                return "data:image/png;base64," + Convert.ToBase64String(outMs.ToArray());
                            }
                        }
                    }
                }
                catch (Exception)
                {
                    return null;
                }
            }

            private void HandleWord(string word, bool hasParam, int param)
            {
                switch (word)
                {
                    case "par":
                        EndParagraph();
                        break;
                    case "line":
                        FlushHex();
                        buf.Append('\n');
                        break;
                    case "tab":
                        FlushHex();
                        buf.Append('\t');
                        break;
                    case "b":
                        FlushText();
                        st.Bold = !hasParam || param != 0;
                        break;
                    case "fs":
                        FlushText();
                        st.FontSize = hasParam && param > 0 ? Math.Max(1, Math.Min(256, param)) : 21;
                        break;
                    case "plain":
                        FlushText();
                        st = new RtfState();
                        break;
                    case "f":
                        FlushText();
                        if (hasParam) st.Font = param;
                        break;
                    case "cf":
                        FlushText();
                        if (hasParam) st.ColorIdx = param;
                        break;
                    case "highlight":
                        FlushText();
                        if (hasParam) st.HighlightIdx = param;
                        break;
                    case "uc":
                        if (hasParam) uc = Math.Max(0, Math.Min(4, param));
                        break;
                    case "u":
                        FlushText();
                        buf.Append((char)(hasParam ? (param & 0xFFFF) : 0));
                        skipFallback = uc;
                        break;
                }
            }

            internal List<RichBlock> Parse()
            {
                ReadHeader();
                int i = 0, n = rtf.Length;
                while (i < n)
                {
                    char ch = rtf[i];
                    if (ch == '{')
                    {
                        if (IsPictGroup(i))
                        {
                            int end = MatchBrace(i);
                            if (end > i)
                            {
                                string uri = PictToDataUri(rtf.Substring(i, end - i + 1));
                                if (!string.IsNullOrEmpty(uri))
                                {
                                    FlushText();
                                    runs.Add(new RichRun { ImageUri = uri });
                                }
                                i = end + 1;
                                continue;
                            }
                        }
                        if (IsSkippedGroup(i))
                        {
                            int end = MatchBrace(i);
                            i = end > i ? end + 1 : i + 1;
                            continue;
                        }
                        stack.Push(st.Copy());
                        i++;
                        continue;
                    }
                    if (ch == '}')
                    {
                        FlushText();
                        if (stack.Count > 0) st = stack.Pop();
                        i++;
                        continue;
                    }
                    if (ch == '\r' || ch == '\n') { i++; continue; }
                    if (ch == '\\')
                    {
                        if (i + 1 >= n) break;
                        char nx = rtf[i + 1];
                        if (nx == '\\' || nx == '{' || nx == '}')
                        {
                            if (skipFallback > 0) skipFallback--;
                            else { FlushHex(); buf.Append(nx); }
                            i += 2;
                            continue;
                        }
                        if (nx == '\'')
                        {
                            if (i + 3 < n)
                            {
                                int hi = HexVal(rtf[i + 2]), lo = HexVal(rtf[i + 3]);
                                if (skipFallback > 0) skipFallback--;
                                else if (hi >= 0 && lo >= 0) hexBytes.Add((byte)((hi << 4) | lo));
                                i += 4;
                                continue;
                            }
                            i += 2;
                            continue;
                        }
                        if (nx == '*') { i += 2; continue; }
                        if (nx == '~')
                        {
                            if (skipFallback > 0) skipFallback--;
                            else { FlushHex(); buf.Append('\u00a0'); }
                            i += 2;
                            continue;
                        }
                        if (nx == '_')
                        {
                            if (skipFallback > 0) skipFallback--;
                            else { FlushHex(); buf.Append('-'); }
                            i += 2;
                            continue;
                        }
                        if (nx == '-') { i += 2; continue; }
                        if (nx == '\r' || nx == '\n')
                        {
                            i += 2;
                            if (nx == '\r' && i < n && rtf[i] == '\n') i++;
                            continue;
                        }
                        int j = i + 1;
                        while (j < n && ((rtf[j] >= 'a' && rtf[j] <= 'z') || (rtf[j] >= 'A' && rtf[j] <= 'Z'))) j++;
                        string word = rtf.Substring(i + 1, j - i - 1);
                        int sign = 1, k = j;
                        if (k < n && rtf[k] == '-') { sign = -1; k++; }
                        int param = 0;
                        bool hasParam = false;
                        while (k < n && rtf[k] >= '0' && rtf[k] <= '9')
                        {
                            param = param * 10 + (rtf[k] - '0');
                            hasParam = true;
                            k++;
                        }
                        if (hasParam) param *= sign;
                        if (k < n && rtf[k] == ' ') k++;
                        i = k;
                        HandleWord(word, hasParam, param);
                        continue;
                    }
                    if (skipFallback > 0) { skipFallback--; i++; continue; }
                    FlushHex();
                    buf.Append(ch);
                    i++;
                }
                FlushText();
                if (blocks.Count == 0 && runs.Count > 0)
                {
                    var b = new RichBlock();
                    b.Runs.AddRange(runs);
                    blocks.Add(b);
                    runs.Clear();
                }
                if (blocks.Count == 0) blocks.Add(new RichBlock());
                return blocks;
            }
        }
    }
}
