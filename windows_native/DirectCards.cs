using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // v3.0.44：四套主题（default / night / eye / ink）动态调色板。
    // 原有调用方继续使用 Theme.Background / Theme.White 等静态属性；切换主题时调用 Theme.Apply(root, name)：
    // 原地更新调色板，并把现有窗体、弹窗与控件的旧主题色映射为新主题色（自定义绘制控件重绘后自动使用新属性值）。
    internal static class Theme
    {
        internal sealed class Palette
        {
            internal string Name = "default";
            internal TokenPalette Tokens;
            internal Color Background, White, Side, Ink, Muted, Green, Border, Selected, Amber, Red, Hover, CodeBg;
            internal Color Disabled, DisabledText, HoverBorder, Focus, PrimaryHover, PrimaryDown, TileBorder, Subtle;
        }

        private static Palette current = Build("default");
        internal static string Current { get { return current.Name; } }
        internal static Color Background { get { return current.Background; } }
        internal static Color White { get { return current.White; } }
        internal static Color Side { get { return current.Side; } }
        internal static Color Ink { get { return current.Ink; } }
        internal static Color Muted { get { return current.Muted; } }
        internal static Color Green { get { return current.Green; } }
        internal static Color Border { get { return current.Border; } }
        internal static Color Selected { get { return current.Selected; } }
        internal static Color Amber { get { return current.Amber; } }
        internal static Color Red { get { return current.Red; } }
        internal static Color Hover { get { return current.Hover; } }
        internal static Color CodeBg { get { return current.CodeBg; } }
        internal static Color Disabled { get { return current.Disabled; } }
        internal static Color DisabledText { get { return current.DisabledText; } }
        internal static Color HoverBorder { get { return current.HoverBorder; } }
        internal static Color Focus { get { return current.Focus; } }
        internal static Color PrimaryHover { get { return current.PrimaryHover; } }
        internal static Color PrimaryDown { get { return current.PrimaryDown; } }
        internal static Color TileBorder { get { return current.TileBorder; } }
        internal static Color Subtle { get { return current.Subtle; } }
        // v3.0.58 设计规范增补：统一 Design Tokens 语义属性（与 Web CSS --color-* / Tk ui_* 一一对应）
        internal static Color SurfaceCanvas { get { return current.Tokens.Canvas; } }
        internal static Color SurfaceSunken { get { return current.Tokens.Sunken; } }
        internal static Color Surface1 { get { return current.Tokens.Surface1; } }
        internal static Color Surface2 { get { return current.Tokens.Surface2; } }
        internal static Color Surface3 { get { return current.Tokens.Surface3; } }
        internal static Color BorderSubtle { get { return current.Tokens.BorderSubtle; } }
        internal static Color BorderDefault { get { return current.Tokens.BorderDefault; } }
        internal static Color BorderStrong { get { return current.Tokens.BorderStrong; } }
        internal static Color TextPrimary { get { return current.Tokens.TextPrimary; } }
        internal static Color TextSecondary { get { return current.Tokens.TextSecondary; } }
        internal static Color TextMuted { get { return current.Tokens.TextMuted; } }
        internal static Color TextFaint { get { return current.Tokens.TextFaint; } }
        internal static Color OnPrimary { get { return current.Tokens.TextOnPrimary; } }
        internal static Color TextLink { get { return current.Tokens.TextLink; } }
        internal static Color Brand { get { return current.Tokens.BrandPrimary; } }
        internal static Color BrandHover { get { return current.Tokens.BrandHover; } }
        internal static Color BrandActive { get { return current.Tokens.BrandActive; } }
        internal static Color BrandSubtle { get { return current.Tokens.BrandSubtle; } }
        internal static Color Danger { get { return current.Tokens.Danger; } }
        internal static Color DangerBg { get { return current.Tokens.DangerBg; } }
        internal static Color DangerText { get { return current.Tokens.DangerText; } }
        internal static Color DangerBorder { get { return current.Tokens.DangerBorder; } }
        internal static Color Success { get { return current.Tokens.Success; } }
        internal static Color SuccessBg { get { return current.Tokens.SuccessBg; } }
        internal static Color SuccessText { get { return current.Tokens.SuccessText; } }
        internal static Color SuccessBorder { get { return current.Tokens.SuccessBorder; } }
        internal static Color Warning { get { return current.Tokens.Warning; } }
        internal static Color WarningBg { get { return current.Tokens.WarningBg; } }
        internal static Color WarningText { get { return current.Tokens.WarningText; } }
        internal static Color WarningBorder { get { return current.Tokens.WarningBorder; } }
        internal static Color Info { get { return current.Tokens.Info; } }
        internal static Color InfoBg { get { return current.Tokens.InfoBg; } }
        internal static Color InfoText { get { return current.Tokens.InfoText; } }
        internal static Color InfoBorder { get { return current.Tokens.InfoBorder; } }
        internal static Color NeutralBg { get { return current.Tokens.NeutralBg; } }
        internal static Color NeutralText { get { return current.Tokens.NeutralText; } }
        internal static Color NeutralBorder { get { return current.Tokens.NeutralBorder; } }
        internal static Color Placeholder { get { return current.Tokens.Placeholder; } }
        internal static Color Overlay { get { return current.Tokens.Overlay; } }
        internal static Color FocusRing { get { return current.Tokens.FocusRing; } }

        internal static Color Mix(Color a, Color b, float t)
        {
            float k = Math.Max(0f, Math.Min(1f, t));
            return Color.FromArgb((int)Math.Round(a.A + (b.A - a.A) * k), (int)Math.Round(a.R + (b.R - a.R) * k),
                (int)Math.Round(a.G + (b.G - a.G) * k), (int)Math.Round(a.B + (b.B - a.B) * k));
        }
        // v3.0.58 修订：状态徽标按语义角色取色（绘制时解析当前主题 token），切换主题无需刷新即可同步变色
        internal static string ToneOf(Color c)
        {
            int v = c.ToArgb();
            if (v == Green.ToArgb()) return "success";
            if (v == Amber.ToArgb()) return "warning";
            if (v == Red.ToArgb()) return "danger";
            if (v == InfoText.ToArgb() || v == Info.ToArgb() || v == Color.FromArgb(37, 99, 235).ToArgb()) return "info";
            if (v == Muted.ToArgb() || v == NeutralText.ToArgb()) return "neutral";
            return "";
        }
        internal static Color ToneColor(string tone)
        {
            if (tone == "success") return SuccessText;
            if (tone == "warning") return WarningText;
            if (tone == "danger") return DangerText;
            if (tone == "info") return InfoText;
            if (tone == "neutral") return NeutralText;
            return Green;
        }
        internal static void BadgeColors(string tone, Color fallback, out Color fg, out Color bg, out Color border)
        {
            if (tone == "success") { fg = SuccessText; bg = SuccessBg; border = SuccessBorder; return; }
            if (tone == "warning") { fg = WarningText; bg = WarningBg; border = WarningBorder; return; }
            if (tone == "danger") { fg = DangerText; bg = DangerBg; border = DangerBorder; return; }
            if (tone == "info") { fg = InfoText; bg = InfoBg; border = InfoBorder; return; }
            if (tone == "neutral") { fg = NeutralText; bg = NeutralBg; border = NeutralBorder; return; }
            fg = fallback; bg = Mix(fallback, Surface1, .88f); border = Mix(fallback, Surface1, .58f);
        }
        internal static readonly Font SmallBold = new Font("Microsoft YaHei UI", 8.25F, FontStyle.Bold);
        internal static readonly Font Normal = new Font("Microsoft YaHei UI", 9.25F), Bold = new Font("Microsoft YaHei UI", 9.25F, FontStyle.Bold), Small = new Font("Microsoft YaHei UI", 8.25F);
        internal static readonly Font Heading = new Font("Microsoft YaHei UI", 15F, FontStyle.Bold);

        internal static string Normalize(string name)
        {
            string n = (name ?? "").Trim().ToLowerInvariant();
            if (n == "night" || n == "eye" || n == "ink") return n;
            return "default";
        }

        internal static string LabelOf(string name)
        {
            string n = Normalize(name);
            if (n == "night") return "黑夜主题";
            if (n == "eye") return "护眼";
            if (n == "ink") return "墨水";
            return "默认";
        }
        // v3.0.58：RichEdit 会把控件默认前景色（即当前主题 Theme.Ink）写入 RTF 颜色表用于段落标记，
        // 切换主题时需要把这个额外颜色条目也映射到新主题的 Theme.Ink。
        internal static string InkHex(string name)
        {
            Color c = Build(Normalize(name)).Ink;
            return c.R.ToString("x2") + c.G.ToString("x2") + c.B.ToString("x2");
        }

        private static Palette Build(string name)
        {
            string n = Normalize(name);
            Palette p = new Palette { Name = n, Tokens = DesignTokens.ForTheme(n) };
            if (n == "night")
            {
                p.Background = Color.FromArgb(15, 20, 25); p.White = Color.FromArgb(22, 29, 36); p.Side = Color.FromArgb(18, 25, 32);
                p.Ink = Color.FromArgb(230, 237, 243); p.Muted = Color.FromArgb(143, 160, 174); p.Green = Color.FromArgb(46, 160, 67);
                p.Border = Color.FromArgb(42, 55, 66); p.Selected = Color.FromArgb(18, 40, 26); p.Amber = Color.FromArgb(210, 153, 34);
                p.Red = Color.FromArgb(248, 81, 73); p.Hover = Color.FromArgb(28, 39, 49); p.CodeBg = Color.FromArgb(27, 36, 44);
            }
            else if (n == "eye")
            {
                p.Background = Color.FromArgb(233, 226, 207); p.White = Color.FromArgb(246, 240, 223); p.Side = Color.FromArgb(239, 231, 211);
                p.Ink = Color.FromArgb(63, 53, 36); p.Muted = Color.FromArgb(125, 111, 86); p.Green = Color.FromArgb(122, 92, 46);
                p.Border = Color.FromArgb(217, 207, 180); p.Selected = Color.FromArgb(230, 234, 208); p.Amber = Color.FromArgb(176, 120, 24);
                p.Red = Color.FromArgb(168, 69, 47); p.Hover = Color.FromArgb(231, 223, 202); p.CodeBg = Color.FromArgb(238, 228, 204);
            }
            else if (n == "ink")
            {
                p.Background = Color.FromArgb(241, 241, 241); p.White = Color.White; p.Side = Color.FromArgb(247, 247, 247);
                p.Ink = Color.FromArgb(16, 16, 16); p.Muted = Color.FromArgb(85, 85, 85); p.Green = Color.FromArgb(26, 26, 26);
                p.Border = Color.FromArgb(207, 207, 207); p.Selected = Color.FromArgb(235, 235, 235); p.Amber = Color.FromArgb(74, 74, 74);
                p.Red = Color.FromArgb(51, 51, 51); p.Hover = Color.FromArgb(233, 233, 233); p.CodeBg = Color.FromArgb(240, 240, 240);
            }
            else
            {
                p.Background = Color.FromArgb(245, 248, 246); p.White = Color.White; p.Side = Color.FromArgb(250, 252, 251);
                p.Ink = Color.FromArgb(25, 42, 35); p.Muted = Color.FromArgb(100, 116, 109); p.Green = Color.FromArgb(8, 124, 64);
                p.Border = Color.FromArgb(218, 228, 222); p.Selected = Color.FromArgb(232, 246, 237); p.Amber = Color.FromArgb(161, 98, 7);
                p.Red = Color.FromArgb(185, 51, 51); p.Hover = Color.FromArgb(241, 246, 242); p.CodeBg = Color.FromArgb(243, 246, 244);
            }
            if (n == "night")
            {
                p.Disabled = Color.FromArgb(30, 38, 46); p.DisabledText = Color.FromArgb(90, 104, 116);
                p.HoverBorder = Color.FromArgb(58, 108, 78); p.Focus = Color.FromArgb(63, 150, 100);
                p.PrimaryHover = Color.FromArgb(63, 185, 80); p.PrimaryDown = Color.FromArgb(35, 134, 54);
                p.TileBorder = Color.FromArgb(36, 70, 46); p.Subtle = Color.FromArgb(20, 27, 34);
            }
            else if (n == "eye")
            {
                p.Disabled = Color.FromArgb(236, 229, 211); p.DisabledText = Color.FromArgb(150, 138, 112);
                p.HoverBorder = Color.FromArgb(168, 152, 108); p.Focus = Color.FromArgb(140, 116, 66);
                p.PrimaryHover = Color.FromArgb(138, 105, 54); p.PrimaryDown = Color.FromArgb(98, 74, 36);
                p.TileBorder = Color.FromArgb(205, 196, 160); p.Subtle = Color.FromArgb(240, 234, 218);
            }
            else if (n == "ink")
            {
                p.Disabled = Color.FromArgb(238, 238, 238); p.DisabledText = Color.FromArgb(145, 145, 145);
                p.HoverBorder = Color.FromArgb(120, 120, 120); p.Focus = Color.FromArgb(70, 70, 70);
                p.PrimaryHover = Color.FromArgb(64, 64, 64); p.PrimaryDown = Color.FromArgb(36, 36, 36);
                p.TileBorder = Color.FromArgb(207, 207, 207); p.Subtle = Color.FromArgb(246, 246, 246);
            }
            else
            {
                p.Disabled = Color.FromArgb(242, 245, 243); p.DisabledText = Color.FromArgb(155, 168, 161);
                p.HoverBorder = Color.FromArgb(130, 188, 149); p.Focus = Color.FromArgb(112, 172, 133);
                p.PrimaryHover = Color.FromArgb(10, 139, 72); p.PrimaryDown = Color.FromArgb(5, 96, 50);
                p.TileBorder = Color.FromArgb(203, 229, 214); p.Subtle = Color.FromArgb(250, 252, 250);
            }
            // v3.0.58 设计规范增补：兼容字段同步到统一 token（Background / Ink 保留历史值以兼容 RTF 颜色映射与回归探针）
            p.Muted = p.Tokens.TextMuted; p.Green = n == "ink" ? p.Tokens.SuccessText : p.Tokens.BrandPrimary; p.Border = p.Tokens.BorderDefault;
            p.Selected = p.Tokens.Selected; p.Amber = p.Tokens.Warning; p.Red = p.Tokens.Danger; p.Hover = p.Tokens.Hover;
            p.Disabled = p.Tokens.DisabledBg; p.DisabledText = p.Tokens.DisabledText; p.HoverBorder = p.Tokens.BorderStrong;
            p.Focus = p.Tokens.Focus; p.PrimaryHover = p.Tokens.BrandHover; p.PrimaryDown = p.Tokens.BrandActive;
            p.TileBorder = p.Tokens.BorderSubtle; p.Subtle = p.Tokens.Surface2;
            return p;
        }

        internal static void Set(string name)
        {
            current = Build(Normalize(name));
        }

        private static void AddMap(Dictionary<int, Color> map, Color oldColor, Color newColor)
        {
            if (oldColor.ToArgb() == newColor.ToArgb()) return;
            if (!map.ContainsKey(oldColor.ToArgb())) map[oldColor.ToArgb()] = newColor;
        }

        internal static void Apply(Control root, string name)
        {
            string target = Normalize(name);
            Palette oldP = current;
            Palette newP = Build(target);
            var map = new Dictionary<int, Color>();
            if (oldP.Name != target)
            {
                AddMap(map, oldP.Background, newP.Background); AddMap(map, oldP.White, newP.White); AddMap(map, oldP.Side, newP.Side);
                AddMap(map, oldP.Ink, newP.Ink); AddMap(map, oldP.Muted, newP.Muted); AddMap(map, oldP.Green, newP.Green);
                AddMap(map, oldP.Border, newP.Border); AddMap(map, oldP.Selected, newP.Selected); AddMap(map, oldP.Amber, newP.Amber);
                AddMap(map, oldP.Red, newP.Red); AddMap(map, oldP.Hover, newP.Hover); AddMap(map, oldP.CodeBg, newP.CodeBg);
                AddMap(map, oldP.Disabled, newP.Disabled); AddMap(map, oldP.DisabledText, newP.DisabledText);
                AddMap(map, oldP.HoverBorder, newP.HoverBorder); AddMap(map, oldP.Focus, newP.Focus);
                AddMap(map, oldP.PrimaryHover, newP.PrimaryHover); AddMap(map, oldP.PrimaryDown, newP.PrimaryDown);
                AddMap(map, oldP.TileBorder, newP.TileBorder); AddMap(map, oldP.Subtle, newP.Subtle);
                // 默认主题硬编码浅色的别名（在非默认主题期间新建的弹窗/控件也能在切换时同步换色）
                Palette def = Build("default");
                AddMap(map, def.Background, newP.Background); AddMap(map, def.White, newP.White); AddMap(map, def.Side, newP.Side);
                AddMap(map, def.Ink, newP.Ink); AddMap(map, def.Muted, newP.Muted); AddMap(map, def.Green, newP.Green);
                AddMap(map, def.Border, newP.Border); AddMap(map, def.Selected, newP.Selected); AddMap(map, def.Amber, newP.Amber);
                AddMap(map, def.Red, newP.Red); AddMap(map, def.Hover, newP.Hover); AddMap(map, def.CodeBg, newP.CodeBg);
                AddMap(map, def.Disabled, newP.Disabled); AddMap(map, def.DisabledText, newP.DisabledText);
                AddMap(map, def.HoverBorder, newP.HoverBorder); AddMap(map, def.Focus, newP.Focus);
                AddMap(map, def.PrimaryHover, newP.PrimaryHover); AddMap(map, def.PrimaryDown, newP.PrimaryDown);
                AddMap(map, def.TileBorder, newP.TileBorder); AddMap(map, def.Subtle, newP.Subtle);
                // v3.0.58 设计规范增补：统一 token 颜色也纳入主题切换映射（含状态色 / 表面层级 / 焦点 / 禁用 / 覆盖层）
                TokenPalette ot = oldP.Tokens, nt = newP.Tokens;
                AddMap(map, ot.Canvas, nt.Canvas); AddMap(map, ot.Sunken, nt.Sunken); AddMap(map, ot.Surface1, nt.Surface1);
                AddMap(map, ot.Surface2, nt.Surface2); AddMap(map, ot.Surface3, nt.Surface3); AddMap(map, ot.Hover, nt.Hover);
                AddMap(map, ot.Selected, nt.Selected); AddMap(map, ot.BorderSubtle, nt.BorderSubtle); AddMap(map, ot.BorderDefault, nt.BorderDefault);
                AddMap(map, ot.BorderStrong, nt.BorderStrong); AddMap(map, ot.TextPrimary, nt.TextPrimary); AddMap(map, ot.TextSecondary, nt.TextSecondary);
                AddMap(map, ot.TextMuted, nt.TextMuted); AddMap(map, ot.TextFaint, nt.TextFaint); AddMap(map, ot.TextLink, nt.TextLink);
                AddMap(map, ot.BrandPrimary, nt.BrandPrimary); AddMap(map, ot.BrandHover, nt.BrandHover); AddMap(map, ot.BrandActive, nt.BrandActive);
                AddMap(map, ot.BrandSubtle, nt.BrandSubtle); AddMap(map, ot.Success, nt.Success); AddMap(map, ot.SuccessBg, nt.SuccessBg);
                AddMap(map, ot.SuccessText, nt.SuccessText); AddMap(map, ot.SuccessBorder, nt.SuccessBorder);
                AddMap(map, ot.Warning, nt.Warning); AddMap(map, ot.WarningBg, nt.WarningBg); AddMap(map, ot.WarningText, nt.WarningText); AddMap(map, ot.WarningBorder, nt.WarningBorder);
                AddMap(map, ot.Danger, nt.Danger); AddMap(map, ot.DangerBg, nt.DangerBg); AddMap(map, ot.DangerText, nt.DangerText); AddMap(map, ot.DangerBorder, nt.DangerBorder);
                AddMap(map, ot.Info, nt.Info); AddMap(map, ot.InfoBg, nt.InfoBg); AddMap(map, ot.InfoText, nt.InfoText); AddMap(map, ot.InfoBorder, nt.InfoBorder);
                AddMap(map, ot.NeutralBg, nt.NeutralBg); AddMap(map, ot.NeutralText, nt.NeutralText); AddMap(map, ot.NeutralBorder, nt.NeutralBorder);
                AddMap(map, ot.Focus, nt.Focus); AddMap(map, ot.DisabledBg, nt.DisabledBg); AddMap(map, ot.DisabledText, nt.DisabledText);
                AddMap(map, Color.FromArgb(205, 217, 211), nt.BorderStrong); AddMap(map, Color.FromArgb(150, 172, 160), nt.Focus);
                AddMap(map, Color.FromArgb(241, 248, 243), newP.Selected); AddMap(map, Color.FromArgb(214, 232, 221), newP.Border);
                AddMap(map, Color.FromArgb(240, 247, 242), newP.Selected); AddMap(map, Color.FromArgb(213, 231, 220), newP.Border);
                AddMap(map, Color.FromArgb(31, 45, 39), newP.Ink); AddMap(map, Color.FromArgb(190, 205, 198), newP.Border);
                AddMap(map, Color.FromArgb(242, 245, 243), newP.Background); AddMap(map, Color.FromArgb(245, 250, 246), newP.Hover);
                AddMap(map, Color.FromArgb(246, 251, 248), newP.White); AddMap(map, Color.FromArgb(236, 247, 240), newP.Hover);
                AddMap(map, Color.FromArgb(243, 246, 245), newP.Hover); AddMap(map, Color.FromArgb(22, 24, 27), newP.Hover);
                if (target == "ink")
                {
                    // 墨水主题：命令行输出卡片等深色区域改为白底黑字
                    map[Color.FromArgb(24, 35, 45).ToArgb()] = Color.White;
                    map[Color.FromArgb(38, 56, 70).ToArgb()] = Color.FromArgb(200, 200, 200);
                    map[Color.FromArgb(226, 235, 240).ToArgb()] = Color.FromArgb(17, 17, 17);
                    map[Color.FromArgb(143, 163, 176).ToArgb()] = Color.FromArgb(85, 85, 85);
                    map[Color.FromArgb(24, 31, 36).ToArgb()] = Color.White;
                    map[Color.FromArgb(50, 82, 103).ToArgb()] = Color.FromArgb(60, 60, 60);
                    map[Color.FromArgb(46, 74, 92).ToArgb()] = Color.FromArgb(50, 50, 50);
                }
            }
            current = newP;
            if (root != null) Recolor(root, map);
            try
            {
                foreach (Form f in Application.OpenForms)
                {
                    if (f != null && !Object.ReferenceEquals(f, root)) Recolor(f, map);
                }
            }
            catch (Exception) { }
            try { ToolStripManager.Renderer = new ThemeMenuRenderer(); } catch (Exception) { }
            // 黑夜主题下把系统标题栏也切到深色（Win10 1809+ / Win11 支持；旧系统自动忽略）
            ApplyTitleBar(root as Form, target == "night");
            try
            {
                foreach (Form f in Application.OpenForms)
                {
                    if (f != null && !Object.ReferenceEquals(f, root)) ApplyTitleBar(f, target == "night");
                }
            }
            catch (Exception) { }
        }

        [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);

        internal static void ApplyTitleBar(Form form, bool dark)
        {
            if (form == null) return;
            try
            {
                if (!form.IsHandleCreated) return;
                int v = dark ? 1 : 0;
                DwmSetWindowAttribute(form.Handle, 20, ref v, sizeof(int));
                DwmSetWindowAttribute(form.Handle, 19, ref v, sizeof(int));
            }
            catch (Exception) { }
        }

        private static Color MapColor(Dictionary<int, Color> map, Color c)
        {
            Color n;
            return map.TryGetValue(c.ToArgb(), out n) ? n : c;
        }

        private static void Recolor(Control c, Dictionary<int, Color> map)
        {
            if (c == null) return;
            try
            {
                ChatFeed feed = c as ChatFeed;
                if (feed != null)
                {
                    // v3.0.58：RichTextBox.ForeColor 赋值会把整篇文本重设为单色（破坏行内代码 / 标题 / 错误提示等语义色），
                    // 因此 ChatFeed 不走通用换色：先读取旧 RTF（在 ForeColor 变化前），按旧主题 -> 新主题逐项映射颜色表，
                    // 再设置底色 / 前景色并回写映射后的 RTF，恢复全部语义色。
                    if (map.Count > 0) feed.RefreshThemeRtf(MapColor(map, feed.BackColor), MapColor(map, feed.ForeColor));
                    c.Invalidate();
                }
                else if (map.Count > 0)
                {
                    bool isButton = c is ButtonBase;
                    Color bc = c.BackColor;
                    if (bc.A == 255) { Color n = MapColor(map, bc); if (n.ToArgb() != bc.ToArgb()) c.BackColor = n; }
                    Color fc = c.ForeColor;
                    // 主按钮白色文字保持白色；其余前景色按调色板映射
                    if (!(isButton && fc.ToArgb() == Color.White.ToArgb()))
                    {
                        Color n = MapColor(map, fc); if (n.ToArgb() != fc.ToArgb()) c.ForeColor = n;
                    }
                    ButtonBase bb = c as ButtonBase;
                    if (bb != null)
                    {
                        Color ob = bb.FlatAppearance.BorderColor; Color nb = MapColor(map, ob);
                        if (nb.ToArgb() != ob.ToArgb()) bb.FlatAppearance.BorderColor = nb;
                        Color om = bb.FlatAppearance.MouseOverBackColor; Color nm = MapColor(map, om);
                        if (nm.ToArgb() != om.ToArgb()) bb.FlatAppearance.MouseOverBackColor = nm;
                        Color od = bb.FlatAppearance.MouseDownBackColor; Color nd = MapColor(map, od);
                        if (nd.ToArgb() != od.ToArgb()) bb.FlatAppearance.MouseDownBackColor = nd;
                    }
                    RoundedFrame rf = c as RoundedFrame;
                    if (rf != null)
                    {
                        rf.FillColor = MapColor(map, rf.FillColor);
                        rf.BorderColor = MapColor(map, rf.BorderColor);
                    }
                    SlimScrollBar sb = c as SlimScrollBar;
                    if (sb != null)
                    {
                        sb.ThumbColor = MapColor(map, sb.ThumbColor);
                        sb.ThumbHoverColor = MapColor(map, sb.ThumbHoverColor);
                    }
                    c.Invalidate();
                }
            }
            catch (Exception) { }
            try
            {
                foreach (Control child in c.Controls) Recolor(child, map);
            }
            catch (Exception) { }
        }
    }

    // v3.0.44：让系统 ContextMenuStrip 也跟随四套主题（黑夜 / 护眼 / 墨水）。
    internal sealed class ThemeColorTable : ProfessionalColorTable
    {
        public override Color MenuItemSelected { get { return Theme.Selected; } }
        public override Color MenuItemSelectedGradientBegin { get { return Theme.Selected; } }
        public override Color MenuItemSelectedGradientEnd { get { return Theme.Selected; } }
        public override Color MenuItemBorder { get { return Theme.BorderSubtle; } }
        public override Color MenuBorder { get { return Theme.BorderSubtle; } }
        public override Color ToolStripDropDownBackground { get { return Theme.Surface1; } }
        public override Color ImageMarginGradientBegin { get { return Theme.Surface1; } }
        public override Color ImageMarginGradientMiddle { get { return Theme.Surface1; } }
        public override Color ImageMarginGradientEnd { get { return Theme.Surface1; } }
        public override Color SeparatorDark { get { return Theme.BorderSubtle; } }
        public override Color SeparatorLight { get { return Theme.BorderSubtle; } }
    }

    internal sealed class ThemeMenuRenderer : ToolStripProfessionalRenderer
    {
        internal ThemeMenuRenderer() : base(new ThemeColorTable()) { RoundedEdges = false; }
        protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e)
        {
            using (var b = new SolidBrush(Theme.Surface1)) e.Graphics.FillRectangle(b, e.AffectedBounds);
        }
        protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e)
        {
            using (var p = new Pen(Theme.BorderSubtle)) e.Graphics.DrawRectangle(p, 0, 0, e.ToolStrip.Width - 1, e.ToolStrip.Height - 1);
        }
        protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e)
        {
            if (!e.Item.Selected || !e.Item.Enabled) return;
            var rect = new Rectangle(2, 0, Math.Max(0, e.Item.Width - 4), e.Item.Height);
            using (var b = new SolidBrush(Theme.Selected)) e.Graphics.FillRectangle(b, rect);
            using (var p = new Pen(Theme.Border)) e.Graphics.DrawRectangle(p, rect.X, rect.Y, rect.Width - 1, rect.Height - 1);
        }
        protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e)
        {
            e.TextColor = !e.Item.Enabled ? Theme.Muted : (e.Item.Selected ? Theme.Green : Theme.Ink);
            base.OnRenderItemText(e);
        }
        protected override void OnRenderSeparator(ToolStripSeparatorRenderEventArgs e)
        {
            int y = e.Item.Height / 2;
            using (var p = new Pen(Theme.Border)) e.Graphics.DrawLine(p, 8, y, e.Item.Width - 8, y);
        }
        protected override void OnRenderImageMargin(ToolStripRenderEventArgs e)
        {
            using (var b = new SolidBrush(Theme.White)) e.Graphics.FillRectangle(b, e.AffectedBounds);
        }
    }

    // Render into the WinForms paint buffer. An HWND render target owns a separate
    // presentation surface that can be empty during a minimize/restore transition.
    // A DC target completes its frame before copying to the WinForms back buffer.
    internal sealed class DirectCanvas : IDisposable
    {
        [StructLayout(LayoutKind.Sequential)] private struct PixelFormat { public uint Format, Alpha; }
        [StructLayout(LayoutKind.Sequential)] private struct TargetProperties { public uint Type; public PixelFormat Pixel; public float DpiX, DpiY; public uint Usage, MinimumLevel; }
        [StructLayout(LayoutKind.Sequential)] private struct DcRect { public int Left, Top, Right, Bottom; public DcRect(Size size) { Left = Top = 0; Right = size.Width; Bottom = size.Height; } }
        [StructLayout(LayoutKind.Sequential)] private struct Rgba { public float R, G, B, A; public Rgba(Color c) { R = c.R / 255f; G = c.G / 255f; B = c.B / 255f; A = c.A / 255f; } }
        [StructLayout(LayoutKind.Sequential)] private struct Rect { public float L, T, R, B; public Rect(RectangleF r) { L = r.Left; T = r.Top; R = r.Right; B = r.Bottom; } }
        [StructLayout(LayoutKind.Sequential)] private struct Rounded { public Rect Rectangle; public float X, Y; public Rounded(RectangleF r, float radius) { Rectangle = new Rect(r); X = Y = radius; } }
        [DllImport("d2d1.dll", ExactSpelling = true)] private static extern int D2D1CreateFactory(uint type, ref Guid iid, IntPtr options, out IntPtr factory);
        [DllImport("dwrite.dll", ExactSpelling = true)] private static extern int DWriteCreateFactory(uint type, ref Guid iid, out IntPtr factory);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int CreateTarget(IntPtr self, ref TargetProperties props, out IntPtr target);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int BindTarget(IntPtr self, IntPtr dc, ref DcRect rect);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int CreateBrush(IntPtr self, ref Rgba color, IntPtr props, out IntPtr brush);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate void BeginDraw(IntPtr self);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int EndDraw(IntPtr self, out ulong a, out ulong b);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate void ClearTarget(IntPtr self, ref Rgba color);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate void FillRound(IntPtr self, ref Rounded rect, IntPtr brush);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate void StrokeRound(IntPtr self, ref Rounded rect, IntPtr brush, float width, IntPtr style);
        [UnmanagedFunctionPointer(CallingConvention.StdCall, CharSet = CharSet.Unicode)] private delegate int CreateFormat(IntPtr self, [MarshalAs(UnmanagedType.LPWStr)] string font, IntPtr collection, int weight, int style, int stretch, float size, [MarshalAs(UnmanagedType.LPWStr)] string locale, out IntPtr format);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int SetFormatEnum(IntPtr self, int value);
        [UnmanagedFunctionPointer(CallingConvention.StdCall, CharSet = CharSet.Unicode)] private delegate void DrawText(IntPtr self, [MarshalAs(UnmanagedType.LPWStr)] string text, uint length, IntPtr format, ref Rect rect, IntPtr brush, uint options, uint measuring);

        private static IntPtr factory, writeFactory;
        private static readonly Dictionary<string, IntPtr> formats = new Dictionary<string, IntPtr>();
        private IntPtr target;
        private readonly Dictionary<int, IntPtr> brushes = new Dictionary<int, IntPtr>();
        internal static int SuccessfulFrames { get; private set; }
#if ITEXE_TEST
        internal static bool CaptureBitmap;
#endif

        private static T Method<T>(IntPtr ptr, int slot) where T : class
        {
            return Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(Marshal.ReadIntPtr(ptr), slot * IntPtr.Size), typeof(T)) as T;
        }
        private static void Check(int hr) { if (hr < 0) Marshal.ThrowExceptionForHR(hr); }
        private static void Release(ref IntPtr ptr) { if (ptr != IntPtr.Zero) { Marshal.Release(ptr); ptr = IntPtr.Zero; } }
        private static void Factories()
        {
            if (factory == IntPtr.Zero) { var id = new Guid("06152247-6f50-465a-9245-118bfd3b6007"); Check(D2D1CreateFactory(0, ref id, IntPtr.Zero, out factory)); }
            if (writeFactory == IntPtr.Zero) { var id = new Guid("b859ee5a-d838-4b5b-a2e8-1adc7d93db48"); Check(DWriteCreateFactory(0, ref id, out writeFactory)); }
        }
        internal static void ReleaseFactories()
        {
            foreach (IntPtr value in formats.Values) { IntPtr p = value; Release(ref p); }
            formats.Clear(); Release(ref writeFactory); Release(ref factory);
        }
        private void Ensure(IntPtr dc, Size size)
        {
            Factories();
            if (target == IntPtr.Zero)
            {
                // DXGI_FORMAT_B8G8R8A8_UNORM and D2D1_ALPHA_MODE_IGNORE.
                var props = new TargetProperties { Type = 1, Pixel = new PixelFormat { Format = 87, Alpha = 3 }, DpiX = 96, DpiY = 96 };
                Check(Method<CreateTarget>(factory, 16)(factory, ref props, out target));
            }
            var rect = new DcRect(size);
            Check(Method<BindTarget>(target, 57)(target, dc, ref rect));
        }
        internal bool Render(Graphics graphics, Size size, Action<DirectCanvas> draw)
        {
#if ITEXE_TEST
            if(CaptureBitmap)return false;
#endif
            if (size.Width < 1 || size.Height < 1) return false;
            IntPtr dc = IntPtr.Zero;
            try
            {
                dc = graphics.GetHdc();
                Ensure(dc, size); Method<BeginDraw>(target, 48)(target); draw(this);
                ulong a, b; Check(Method<EndDraw>(target, 49)(target, out a, out b)); SuccessfulFrames++; return true;
            }
            catch { Dispose(); return false; }
            finally { if (dc != IntPtr.Zero) graphics.ReleaseHdc(dc); }
        }
        private IntPtr Brush(Color color)
        {
            IntPtr brush; int key = color.ToArgb(); if (brushes.TryGetValue(key, out brush)) return brush;
            var rgba = new Rgba(color); Check(Method<CreateBrush>(target, 8)(target, ref rgba, IntPtr.Zero, out brush)); brushes[key] = brush; return brush;
        }
        internal void Clear(Color color) { var rgba = new Rgba(color); Method<ClearTarget>(target, 47)(target, ref rgba); }
        internal void Card(RectangleF rectangle, float radius, Color fill, Color border)
        {
            var r = new Rounded(rectangle, radius); Method<FillRound>(target, 19)(target, ref r, Brush(fill));
            Method<StrokeRound>(target, 18)(target, ref r, Brush(border), 1f, IntPtr.Zero);
        }
        internal void Text(string text, RectangleF bounds, float size, bool bold, Color color, bool centered = false)
        {
            if (String.IsNullOrEmpty(text) || bounds.Width <= 0 || bounds.Height <= 0) return;
            string key = size.ToString("F1", System.Globalization.CultureInfo.InvariantCulture) + (bold ? "b" : "n") + (centered ? "c" : "l"); IntPtr format;
            if (!formats.TryGetValue(key, out format))
            {
                Check(Method<CreateFormat>(writeFactory, 15)(writeFactory, "Microsoft YaHei UI", IntPtr.Zero, bold ? 600 : 400, 0, 5, size, "zh-CN", out format));
                Check(Method<SetFormatEnum>(format, 5)(format, 1)); // no wrapping; clip long labels
                if (centered) { Check(Method<SetFormatEnum>(format, 3)(format, 2)); Check(Method<SetFormatEnum>(format, 4)(format, 2)); }
                formats[key] = format;
            }
            var r = new Rect(bounds); Method<DrawText>(target, 27)(target, text, (uint)text.Length, format, ref r, Brush(color), 2, 0);
        }
        public void Dispose()
        {
            foreach (IntPtr value in brushes.Values) { IntPtr p = value; Release(ref p); }
            brushes.Clear(); Release(ref target);
        }
    }

    internal sealed class Card
    {
        internal string Id, Title, Subtitle, Detail, Badge, Tooltip;
        private Color badgeColor = Theme.Green;
        private string badgeTone = "success";
        // v3.0.58 修订：BadgeColor 保存语义角色，读取时按当前主题解析 token，主题切换后无需重建列表即可变色
        internal Color BadgeColor
        {
            get { return badgeTone.Length > 0 ? Theme.ToneColor(badgeTone) : badgeColor; }
            set { badgeColor = value; badgeTone = Theme.ToneOf(value); }
        }
        internal string BadgeTone { get { return badgeTone; } }
        internal Card(string id, string title, string subtitle = "", string detail = "", string badge = "") { Id = id; Title = title; Subtitle = subtitle; Detail = detail; Badge = badge; }
    }

    // Viewport-only drawing: the device/check/fix lists do not create a control per row.
    internal sealed class CardList : Control
    {
        private readonly DirectCanvas canvas = new DirectCanvas();
        private readonly SlimScrollBar scroll = new SlimScrollBar { Dock = DockStyle.Right, TabStop = false, Width = 12, BackColor = Color.White, AccessibleName = "列表滚动条" };
        private readonly ToolTip cardTips = new ToolTip { InitialDelay = 350, ReshowDelay = 100, AutoPopDelay = 8000 };
        private int cardTipIndex = -1;
        private readonly HashSet<string> multi = new HashSet<string>();
        private List<Card> cards = new List<Card>();
        private int selected = -1;
        private int anchor = -1;
        private float scale = 1f;
        private int rowHeight = 74;
        internal string EmptyText = "暂无记录";
        internal bool Compact;
        internal bool MultiSelect;
        internal event Action<Card> CardClicked;
        internal event Action<Card> CardSelected;
        internal Card Selected { get { return selected >= 0 && selected < cards.Count ? cards[selected] : null; } }
        internal List<Card> Items { get { return cards; } }
        internal string SelectedId { get { return Selected == null ? "" : Selected.Id; } }
        internal int MultiCount { get { return multi.Count; } }
        internal List<Card> SelectedCards
        {
            get
            {
                var result = new List<Card>();
                if (multi.Count > 0)
                {
                    foreach (var card in cards) if (multi.Contains(card.Id)) result.Add(card);
                }
                else if (Selected != null) result.Add(Selected);
                return result;
            }
        }

        internal CardList()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.Selectable, true);
            BackColor = Color.White; TabStop = true; Controls.Add(scroll);
            scroll.ValueChanged += delegate { Invalidate(); }; scroll.Visible = false;
        }
        internal void SetCards(List<Card> items, string selectId = null)
        {
            string prev = selectId ?? SelectedId; cards = items ?? new List<Card>();
            if (!MultiSelect) multi.Clear();
            else
            {
                var valid = new HashSet<string>(); foreach (var card in cards) valid.Add(card.Id);
                multi.RemoveWhere(id => !valid.Contains(id));
            }
            selected = cards.FindIndex(c => c.Id == prev); if (selected < 0 && cards.Count > 0 && selectId == null) selected = 0;
            anchor = selected;
            UpdateScroll(); Invalidate();
        }
        internal void SelectId(string id)
        {
            int index = cards.FindIndex(c => c.Id == id); if (index >= 0) SelectIndex(index);
        }
        internal void ToggleMulti(int index)
        {
            if (index < 0 || index >= cards.Count) return;
            if (!MultiSelect) { SelectIndex(index); return; }
            string id = cards[index].Id;
            if (!multi.Remove(id)) multi.Add(id);
            selected = index; anchor = index; EnsureVisible(index);
            Invalidate(); if (CardSelected != null) CardSelected(cards[index]);
        }
        internal void SelectAll()
        {
            if (cards.Count == 0) return;
            multi.Clear(); foreach (var card in cards) multi.Add(card.Id);
            selected = 0; anchor = 0; EnsureVisible(0);
            Invalidate(); if (CardSelected != null) CardSelected(cards[0]);
        }
        internal void ClearMultiSelection()
        {
            if (multi.Count == 0) return;
            multi.Clear(); Invalidate();
        }
        private void SelectRange(int index)
        {
            if (index < 0 || index >= cards.Count) return;
            if (anchor < 0 || anchor >= cards.Count) anchor = selected >= 0 ? selected : index;
            multi.Clear();
            int start = Math.Min(anchor, index), end = Math.Max(anchor, index);
            for (int i = start; i <= end; i++) multi.Add(cards[i].Id);
            selected = index; EnsureVisible(index);
            Invalidate(); if (CardSelected != null) CardSelected(cards[index]);
        }
        private void EnsureVisible(int index)
        {
            if (rowHeight * index < scroll.Value) scroll.Value = rowHeight * index;
            else if (rowHeight * (index + 1) > scroll.Value + Height) scroll.Value = Math.Min(ScrollMax(), Math.Max(0, rowHeight * (index + 1) - Height));
        }
        private void SelectIndex(int index)
        {
            if (index < 0 || index >= cards.Count) return;
            multi.Clear(); anchor = index; selected = index; EnsureVisible(index);
            Invalidate(); if (CardSelected != null) CardSelected(cards[index]);
        }
        private RectangleF CheckBounds(int index)
        {
            RectangleF r = CardBounds(index);
            return new RectangleF(r.X + 8 * scale, r.Y + (r.Height - 17 * scale) / 2f, 17 * scale, 17 * scale);
        }
        private int ScrollMax() { return Math.Max(0, scroll.Maximum - scroll.LargeChange + 1); }
        private void UpdateScroll()
        {
            rowHeight = Math.Max(32, (int)((Compact ? 57 : 77) * scale));
            scroll.LargeChange = Math.Max(1, Height); scroll.SmallChange = rowHeight;
            scroll.Maximum = Math.Max(0, cards.Count * rowHeight - 1); scroll.Visible = cards.Count * rowHeight > Height;
            if (scroll.Value > ScrollMax()) scroll.Value = ScrollMax();
        }
        protected override void OnResize(EventArgs e) { base.OnResize(e); UpdateScroll(); }
        protected override void OnHandleDestroyed(EventArgs e) { canvas.Dispose(); base.OnHandleDestroyed(e); }
        protected override void OnPaintBackground(PaintEventArgs e) { }
        private int ContentWidth { get { return Math.Max(1, Width - (scroll.Visible ? scroll.Width : 0)); } }
        protected override void OnPaint(PaintEventArgs e)
        {
            float dpi = e.Graphics.DpiX / 96f;
            if (Math.Abs(scale - dpi) > .01f) { scale = dpi; UpdateScroll(); }
            if (!canvas.Render(e.Graphics, ClientSize, DrawDirect)) DrawFallback(e.Graphics);
        }
        private RectangleF CardBounds(int index) { float pad = 5 * scale; return new RectangleF(pad, index * rowHeight - scroll.Value + pad, Math.Max(2, ContentWidth - 2 * pad - 1), rowHeight - 2 * pad); }
        // v3.0.58 修订：按字符类别估算徽标文字宽度（CJK / 数字 / 符号），胶囊宽度贴合文字避免过宽或过窄
        private static float BadgeTextWidth(string text)
        {
            float w = 0f;
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (ch >= 0x2E80) w += 12f;
                else if (ch == ' ') w += 3.5f;
                else if (ch == '·' || ch == '.' || ch == ',' || ch == ':' || ch == ';' || ch == '!') w += 5f;
                else if (ch >= '0' && ch <= '9') w += 7f;
                else w += 6.5f;
            }
            return w;
        }
        private void DrawDirect(DirectCanvas d)
        {
            d.Clear(BackColor);
            if (cards.Count == 0) { d.Text(EmptyText, new RectangleF(10 * scale, 12 * scale, ContentWidth - 20 * scale, 30 * scale), 12 * scale, false, Theme.Muted); return; }
            for (int i = Math.Max(0, scroll.Value / rowHeight); i < cards.Count && i * rowHeight < scroll.Value + Height; i++)
            {
                Card c = cards[i]; RectangleF r = CardBounds(i);
                bool inMulti = MultiSelect && multi.Contains(c.Id);
                bool active = i == selected || inMulti;
                d.Card(r, 7 * scale, active ? Theme.Selected : Theme.White, active ? Color.FromArgb(119, 182, 140) : Theme.Border);
                if (MultiSelect)
                {
                    RectangleF box = CheckBounds(i);
                    d.Card(box, 4.5f * scale, inMulti ? Theme.Green : Theme.White, inMulti ? Theme.Green : Color.FromArgb(190, 205, 198));
                    if (inMulti) d.Text("✓", box, 10.5f * scale, true, Theme.White, true);
                }
                float left = r.X + (MultiSelect ? 30 * scale : 9 * scale);
                float right = r.Right - 9 * scale;
                float badgeWidth = String.IsNullOrEmpty(c.Badge) ? 0 : Math.Min(r.Width * .48f, (BadgeTextWidth(c.Badge) + 18f) * scale);
                d.Text(c.Title, new RectangleF(left, r.Y + 7 * scale, Math.Max(10, right - left - badgeWidth), 20 * scale), 13 * scale, true, Theme.TextPrimary);
                if (!String.IsNullOrEmpty(c.Badge))
                {
                    // v3.0.58 修订：状态徽标为纯文字胶囊（不再绘制前置圆点），按当前主题语义色实时取色并居中排版
                    Color bfg, bbg, bborder;
                    Theme.BadgeColors(c.BadgeTone, c.BadgeColor, out bfg, out bbg, out bborder);
                    RectangleF br = new RectangleF(r.Right - badgeWidth - 3 * scale, r.Y + 8 * scale, badgeWidth, 19 * scale);
                    d.Card(br, 9.5f * scale, bbg, bborder);
                    d.Text(c.Badge, new RectangleF(br.X + 2 * scale, br.Y, Math.Max(4, br.Width - 4 * scale), br.Height), 11.5f * scale, true, bfg, true);
                }
                d.Text(c.Subtitle, new RectangleF(left, r.Y + 28 * scale, Math.Max(10, right - left), 18 * scale), 11.5f * scale, false, Theme.TextMuted);
                if (!Compact) d.Text(c.Detail, new RectangleF(left, r.Y + 45 * scale, Math.Max(10, right - left), 18 * scale), 11 * scale, false, Theme.Muted);
            }
        }
        private void DrawFallback(Graphics g)
        {
            g.Clear(BackColor); g.SmoothingMode = SmoothingMode.AntiAlias;
            if (cards.Count == 0) { TextRenderer.DrawText(g, EmptyText, Theme.Small, new Rectangle(10, 12, ContentWidth - 20, 30), Theme.Muted, TextFormatFlags.EndEllipsis); return; }
            for (int i = Math.Max(0, scroll.Value / rowHeight); i < cards.Count && i * rowHeight < scroll.Value + Height; i++)
            {
                Rectangle r = Rectangle.Round(CardBounds(i)); Card c = cards[i];
                bool inMulti = MultiSelect && multi.Contains(c.Id);
                bool active = i == selected || inMulti;
                Shapes.Card(g,r,7*scale,active ? Theme.Selected : Theme.White,active ? Color.FromArgb(119,182,140) : Theme.Border);
                int offset = MultiSelect ? 30 : 8;
                if (MultiSelect)
                {
                    Rectangle box = Rectangle.Round(CheckBounds(i));
                    Shapes.Card(g, box, 4.5f * scale, inMulti ? Theme.Green : Theme.White, inMulti ? Theme.Green : Color.FromArgb(190, 205, 198));
                    if (inMulti) TextRenderer.DrawText(g, "✓", Theme.Small, box, Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix);
                }
                int badgeWidth = String.IsNullOrEmpty(c.Badge) ? 0 : Math.Min(r.Width / 2, (int)Math.Ceiling(BadgeTextWidth(c.Badge) + 18f));
                int textX = r.X + (int)Math.Round(offset * scale);
                int lineWidth = Math.Max(1, r.Right - textX - 8);
                TextRenderer.DrawText(g, c.Title, Theme.Bold, new Rectangle(textX, r.Y + 6, Math.Max(1, lineWidth - badgeWidth), 20), Theme.TextPrimary, TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
                if (!String.IsNullOrEmpty(c.Badge))
                {
                    Color bfg, bbg, bborder;
                    Theme.BadgeColors(c.BadgeTone, c.BadgeColor, out bfg, out bbg, out bborder);
                    Rectangle pill = new Rectangle(r.Right - badgeWidth - 3, r.Y + 7, badgeWidth, 20);
                    Shapes.Card(g, pill, 10f * scale, bbg, bborder);
                    TextRenderer.DrawText(g, c.Badge, Theme.SmallBold, new Rectangle(pill.X + 2, pill.Y, Math.Max(4, pill.Width - 4), pill.Height), bfg,
                        TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                }
                TextRenderer.DrawText(g, c.Subtitle ?? "", Theme.Small, new Rectangle(textX, r.Y + 27, lineWidth, 18), Theme.TextMuted, TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
                if (!Compact) TextRenderer.DrawText(g, c.Detail ?? "", Theme.Small, new Rectangle(textX, r.Y + 44, lineWidth, 18), Theme.TextMuted, TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
            }
        }
        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            int index = (e.Y + scroll.Value) / rowHeight;
            if (index != cardTipIndex)
            {
                cardTipIndex = index;
                Card card = index >= 0 && index < cards.Count ? cards[index] : null;
                cardTips.SetToolTip(this, card == null ? "" : (card.Tooltip ?? ""));
            }
        }
        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            if (cardTipIndex != -1) { cardTipIndex = -1; cardTips.SetToolTip(this, ""); }
        }
        protected override void Dispose(bool disposing)
        {
            if (disposing) cardTips.Dispose();
            base.Dispose(disposing);
        }
        protected override void OnMouseWheel(MouseEventArgs e) { base.OnMouseWheel(e); scroll.Value = Math.Max(0, Math.Min(ScrollMax(), scroll.Value - Math.Sign(e.Delta) * rowHeight * 2)); }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e); Focus(); int index = (e.Y + scroll.Value) / rowHeight;
            bool valid = index >= 0 && index < cards.Count;
            if (e.Button == MouseButtons.Right)
            {
                if (!valid) return;
                if (MultiSelect && multi.Contains(cards[index].Id)) { selected = index; anchor = index; EnsureVisible(index); Invalidate(); if (CardSelected != null) CardSelected(cards[index]); }
                else SelectIndex(index);
                return;
            }
            if (!valid) return;
            if (MultiSelect && e.Button == MouseButtons.Left)
            {
                bool ctrl = (ModifierKeys & Keys.Control) != 0;
                bool shift = (ModifierKeys & Keys.Shift) != 0;
                bool check = CheckBounds(index).Contains(e.Location);
                if (check || ctrl) ToggleMulti(index);
                else if (shift) SelectRange(index);
                else SelectIndex(index);
                if (!check && !ctrl && !shift && CardClicked != null) CardClicked(cards[index]);
                return;
            }
            SelectIndex(index);
            if (e.Button == MouseButtons.Left && CardClicked != null) CardClicked(cards[index]);
        }
        protected override bool IsInputKey(Keys keyData) { return keyData == Keys.Up || keyData == Keys.Down || keyData == Keys.Space || base.IsInputKey(keyData); }
        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (MultiSelect && e.Control && e.KeyCode == Keys.A) { SelectAll(); e.Handled = true; return; }
            if (e.KeyCode == Keys.Down || e.KeyCode == Keys.Up)
            {
                if (cards.Count == 0) { e.Handled = true; return; }
                int next = Math.Max(0, Math.Min(cards.Count - 1, selected + (e.KeyCode == Keys.Down ? 1 : -1)));
                if (MultiSelect && e.Shift) SelectRange(next); else SelectIndex(next);
                e.Handled = true; return;
            }
            if (MultiSelect && e.KeyCode == Keys.Space && selected >= 0) { ToggleMulti(selected); e.Handled = true; return; }
            if (e.KeyCode == Keys.Enter && Selected != null && CardClicked != null) CardClicked(Selected);
        }
    }
}
