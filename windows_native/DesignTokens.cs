using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // v3.0.58 设计规范增补：统一 Design Tokens（原生 / WebView2 / Tk 三端共享语义命名，唯一数据源 app/design_tokens.json）。
    // 原生端以静态字段镜像同一套 token，Theme.Token* 属性直接读取；旧 Theme 字段保留兼容历史行为。
    internal sealed class TokenPalette
    {
        internal string Name;
        internal Color Canvas, Sunken, Surface1, Surface2, Surface3, Hover, Selected, Overlay;
        internal Color BorderSubtle, BorderDefault, BorderStrong;
        internal Color TextPrimary, TextSecondary, TextMuted, TextFaint, TextOnPrimary, TextLink, TextCode;
        internal Color BrandPrimary, BrandHover, BrandActive, BrandSubtle;
        internal Color Success, SuccessBg, SuccessText, SuccessBorder;
        internal Color Warning, WarningBg, WarningText, WarningBorder;
        internal Color Danger, DangerBg, DangerText, DangerBorder;
        internal Color Info, InfoBg, InfoText, InfoBorder;
        internal Color Neutral, NeutralBg, NeutralText, NeutralBorder;
        internal Color Focus, FocusRing, DisabledBg, DisabledText, Placeholder;
    }

    internal static class DesignTokens
    {
        // foundation（与 design_tokens.json 数值一致）
        internal const float RadiusXs = 4f, RadiusSm = 6f, RadiusMd = 8f, RadiusLg = 10f, RadiusXl = 12f, Radius2xl = 16f;
        internal const float RadiusControl = 8f, RadiusCard = 12f, RadiusModal = 16f;
        internal const int Spacing1 = 4, Spacing2 = 8, Spacing3 = 12, Spacing4 = 16, Spacing5 = 20, Spacing6 = 24, Spacing8 = 32;
        internal const int MotionFastMs = 150, MotionBaseMs = 180, MotionSlowMs = 200;
        internal const float IconStroke = 1.75f;
        internal const int IconSize = 16, IconSmall = 14, IconLarge = 20;
        internal const float FocusRingWidth = 2f;
        // v3.0.58 第 13 项：界面密度 token（舒适 / 紧凑，与 app/design_tokens.json foundation.density 对齐）
        internal const int DensityComfortableControl = 38, DensityComfortableRow = 44;
        internal const int DensityCompactControl = 32, DensityCompactRow = 36;
        internal const string FontSans = "Microsoft YaHei UI";
        internal const string FontMono = "Cascadia Mono";
        internal const string FontMonoFallback = "Consolas";

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SystemParametersInfo(uint action, uint param, ref int value, uint winIni);

        internal static bool PrefersReducedMotion()
        {
            string env = Environment.GetEnvironmentVariable("ITEXE_REDUCE_MOTION");
            if (!String.IsNullOrEmpty(env))
            {
                string v = env.Trim().ToLowerInvariant();
                if (v == "1" || v == "true" || v == "yes" || v == "on") return true;
                if (v == "0" || v == "false" || v == "no" || v == "off") return false;
            }
            try
            {
                int enabled = 1;
                // SPI_GETCLIENTAREAANIMATION = 0x1042：系统“显示动画”关闭时视为减弱动态效果
                if (SystemParametersInfo(0x1042, 0, ref enabled, 0)) return enabled == 0;
            }
            catch (Exception) { }
            return false;
        }

        internal static int MotionDuration(int ms)
        {
            return PrefersReducedMotion() ? 0 : ms;
        }

        internal static string Normalize(string name)
        {
            string n = (name ?? "").Trim().ToLowerInvariant();
            if (n == "night" || n == "eye" || n == "ink") return n;
            return "default";
        }

        private static Color Hex(uint rgb)
        {
            return Color.FromArgb((int)((rgb >> 16) & 0xFF), (int)((rgb >> 8) & 0xFF), (int)(rgb & 0xFF));
        }

        private static Color Rgba(int r, int g, int b, double alpha)
        {
            return Color.FromArgb((int)Math.Round(alpha * 255.0), r, g, b);
        }

        internal static TokenPalette ForTheme(string name)
        {
            string n = Normalize(name);
            TokenPalette p = new TokenPalette();
            p.Name = n;
            if (n == "night")
            {
                p.Canvas = Hex(0x0f1419); p.Sunken = Hex(0x0b1015); p.Surface1 = Hex(0x161d24); p.Surface2 = Hex(0x1b242d);
                p.Surface3 = Hex(0x1e2830); p.Hover = Hex(0x1c2731); p.Selected = Hex(0x17331f); p.Overlay = Rgba(0, 0, 0, .62);
                p.BorderSubtle = Hex(0x222d37); p.BorderDefault = Hex(0x2a3742); p.BorderStrong = Hex(0x5d7285);
                p.TextPrimary = Hex(0xe6edf3); p.TextSecondary = Hex(0xc9d4de); p.TextMuted = Hex(0x9fb0be); p.TextFaint = Hex(0x7f92a1);
                p.TextOnPrimary = Hex(0xffffff); p.TextLink = Hex(0x7ee787); p.TextCode = Hex(0x7ee787);
                p.BrandPrimary = Hex(0x1f7a33); p.BrandHover = Hex(0x2ea043); p.BrandActive = Hex(0x1a6a2b); p.BrandSubtle = Hex(0x12281a);
                p.Success = Hex(0x3fb950); p.SuccessBg = Hex(0x12281a); p.SuccessText = Hex(0x7ee787); p.SuccessBorder = Hex(0x1f5a2c);
                p.Warning = Hex(0xd29922); p.WarningBg = Hex(0x2b2312); p.WarningText = Hex(0xf0c65a); p.WarningBorder = Hex(0x4a3a18);
                p.Danger = Hex(0xf85149); p.DangerBg = Hex(0x331416); p.DangerText = Hex(0xff9b95); p.DangerBorder = Hex(0x5a2426);
                p.Info = Hex(0x58a6ff); p.InfoBg = Hex(0x0d2538); p.InfoText = Hex(0x9ecbff); p.InfoBorder = Hex(0x1f4a6b);
                p.Neutral = Hex(0x9fb0be); p.NeutralBg = Hex(0x1e2830); p.NeutralText = Hex(0xc9d4de); p.NeutralBorder = Hex(0x3a4a57);
                p.Focus = Hex(0x58a6ff); p.FocusRing = Rgba(88, 166, 255, .32); p.DisabledBg = Hex(0x1e2830); p.DisabledText = Hex(0x90a2b1); p.Placeholder = Hex(0x8fa0ae);
                return p;
            }
            if (n == "eye")
            {
                p.Canvas = Hex(0xe9e2cf); p.Sunken = Hex(0xded5bd); p.Surface1 = Hex(0xf6f0df); p.Surface2 = Hex(0xefe8d6);
                p.Surface3 = Hex(0xe7dfca); p.Hover = Hex(0xe7dfca); p.Selected = Hex(0xdde5c4); p.Overlay = Rgba(48, 36, 18, .42);
                p.BorderSubtle = Hex(0xe6dec8); p.BorderDefault = Hex(0xd9cfb4); p.BorderStrong = Hex(0x8f7c56);
                p.TextPrimary = Hex(0x3f3524); p.TextSecondary = Hex(0x4f422e); p.TextMuted = Hex(0x695c45); p.TextFaint = Hex(0x82735a);
                p.TextOnPrimary = Hex(0xffffff); p.TextLink = Hex(0x5a4a1e); p.TextCode = Hex(0x4f5f22);
                p.BrandPrimary = Hex(0x6c4f24); p.BrandHover = Hex(0x7d5d2e); p.BrandActive = Hex(0x5a411d); p.BrandSubtle = Hex(0xe8e2cd);
                p.Success = Hex(0x55691f); p.SuccessBg = Hex(0xe6ead0); p.SuccessText = Hex(0x445516); p.SuccessBorder = Hex(0xb8c58c);
                p.Warning = Hex(0x8a5a12); p.WarningBg = Hex(0xf3e4bd); p.WarningText = Hex(0x6b430b); p.WarningBorder = Hex(0xd3b476);
                p.Danger = Hex(0x8f3522); p.DangerBg = Hex(0xf2dcd2); p.DangerText = Hex(0x7a2a1a); p.DangerBorder = Hex(0xd8a695);
                p.Info = Hex(0x2f5d6b); p.InfoBg = Hex(0xdfe9e5); p.InfoText = Hex(0x244b57); p.InfoBorder = Hex(0xa9c3c0);
                p.Neutral = Hex(0x695c45); p.NeutralBg = Hex(0xede5d2); p.NeutralText = Hex(0x4b3f2d); p.NeutralBorder = Hex(0xcfc3a5);
                p.Focus = Hex(0x6c4f24); p.FocusRing = Rgba(108, 79, 36, .28); p.DisabledBg = Hex(0xede5d2); p.DisabledText = Hex(0x6d5f47); p.Placeholder = Hex(0x7d6f56);
                return p;
            }
            if (n == "ink")
            {
                // 墨水主题：主色仍为墨黑，但状态 / 信息 / 危险 / 焦点使用低饱和的墨蓝、靛青、克制红等彩色 token，避免全靠灰阶丢失层级
                p.Canvas = Hex(0xf1f1f1); p.Sunken = Hex(0xe8e8e8); p.Surface1 = Hex(0xffffff); p.Surface2 = Hex(0xf7f7f7);
                p.Surface3 = Hex(0xebebeb); p.Hover = Hex(0xececec); p.Selected = Hex(0xe2e2e2); p.Overlay = Rgba(0, 0, 0, .45);
                p.BorderSubtle = Hex(0xe3e3e3); p.BorderDefault = Hex(0xcfcfcf); p.BorderStrong = Hex(0x858585);
                p.TextPrimary = Hex(0x101010); p.TextSecondary = Hex(0x262626); p.TextMuted = Hex(0x505050); p.TextFaint = Hex(0x6a6a6a);
                p.TextOnPrimary = Hex(0xffffff); p.TextLink = Hex(0x1b4f8a); p.TextCode = Hex(0x111111);
                p.BrandPrimary = Hex(0x1a1a1a); p.BrandHover = Hex(0x333333); p.BrandActive = Hex(0x000000); p.BrandSubtle = Hex(0xebebeb);
                p.Success = Hex(0x1f5d3a); p.SuccessBg = Hex(0xe6f0ea); p.SuccessText = Hex(0x17482c); p.SuccessBorder = Hex(0xa9c7b6);
                p.Warning = Hex(0x7a5200); p.WarningBg = Hex(0xf5ecd4); p.WarningText = Hex(0x604000); p.WarningBorder = Hex(0xd8c18a);
                p.Danger = Hex(0x992b2b); p.DangerBg = Hex(0xf7e6e6); p.DangerText = Hex(0x7f1d1d); p.DangerBorder = Hex(0xdfb3b3);
                p.Info = Hex(0x1f4e79); p.InfoBg = Hex(0xe6eef7); p.InfoText = Hex(0x173f6b); p.InfoBorder = Hex(0xb3c8df);
                p.Neutral = Hex(0x505050); p.NeutralBg = Hex(0xececec); p.NeutralText = Hex(0x303030); p.NeutralBorder = Hex(0xc4c4c4);
                p.Focus = Hex(0x1f4e79); p.FocusRing = Rgba(31, 78, 121, .28); p.DisabledBg = Hex(0xececec); p.DisabledText = Hex(0x5c5c5c); p.Placeholder = Hex(0x666666);
                return p;
            }
            p.Canvas = Hex(0xf3f4f6); p.Sunken = Hex(0xe9edf0); p.Surface1 = Hex(0xffffff); p.Surface2 = Hex(0xf7f9f8);
            p.Surface3 = Hex(0xeef3f0); p.Hover = Hex(0xf1f6f2); p.Selected = Hex(0xe8f6ed); p.Overlay = Rgba(15, 23, 42, .45);
            p.BorderSubtle = Hex(0xedf0f2); p.BorderDefault = Hex(0xe5e7eb); p.BorderStrong = Hex(0x7d8996);
            p.TextPrimary = Hex(0x111827); p.TextSecondary = Hex(0x374151); p.TextMuted = Hex(0x5f6874); p.TextFaint = Hex(0x7c8794);
            p.TextOnPrimary = Hex(0xffffff); p.TextLink = Hex(0x066a36); p.TextCode = Hex(0x0b6b3a);
            p.BrandPrimary = Hex(0x087c40); p.BrandHover = Hex(0x066a36); p.BrandActive = Hex(0x05592d); p.BrandSubtle = Hex(0xe8f8ef);
            p.Success = Hex(0x078a47); p.SuccessBg = Hex(0xe8f8ef); p.SuccessText = Hex(0x066a36); p.SuccessBorder = Hex(0xa7e3c2);
            p.Warning = Hex(0xb45309); p.WarningBg = Hex(0xfef3c7); p.WarningText = Hex(0x7c2d12); p.WarningBorder = Hex(0xf5c76a);
            p.Danger = Hex(0xc62828); p.DangerBg = Hex(0xfee2e2); p.DangerText = Hex(0x991b1b); p.DangerBorder = Hex(0xf3b4b4);
            p.Info = Hex(0x1d4ed8); p.InfoBg = Hex(0xe6f0ff); p.InfoText = Hex(0x1e40af); p.InfoBorder = Hex(0xb9d2fb);
            p.Neutral = Hex(0x5f6874); p.NeutralBg = Hex(0xeef1f4); p.NeutralText = Hex(0x374151); p.NeutralBorder = Hex(0xd5dbe1);
            p.Focus = Hex(0x087c40); p.FocusRing = Rgba(8, 124, 64, .24); p.DisabledBg = Hex(0xeef1f0); p.DisabledText = Hex(0x5f6874); p.Placeholder = Hex(0x6b7280);
            return p;
        }
    }

    // 弹层出现动效：使用 MotionBaseMs(180ms) 三次缓出淡入；系统开启“减弱动态效果”时立即完全显示。
    internal static class Motion
    {
        internal static void FadeIn(Form form)
        {
            if (form == null || form.IsDisposed || DesignTokens.PrefersReducedMotion()) return;
            try
            {
                if (!form.IsHandleCreated) return;
                form.Opacity = 0.01;
                int elapsed = 0;
                int duration = Math.Max(1, DesignTokens.MotionBaseMs);
                Timer timer = new Timer();
                timer.Interval = 16;
                timer.Tick += delegate
                {
                    elapsed += timer.Interval;
                    if (form.IsDisposed)
                    {
                        timer.Stop();
                        timer.Dispose();
                        return;
                    }
                    double t = Math.Min(1.0, elapsed / (double)duration);
                    double eased = 1.0 - Math.Pow(1.0 - t, 3.0);
                    try { form.Opacity = 0.01 + 0.99 * eased; }
                    catch (Exception) { }
                    if (t >= 1.0)
                    {
                        timer.Stop();
                        timer.Dispose();
                        try { form.Opacity = 1.0; }
                        catch (Exception) { }
                    }
                };
                timer.Start();
            }
            catch (Exception)
            {
                try { form.Opacity = 1.0; } catch (Exception) { }
            }
        }
    }
}
