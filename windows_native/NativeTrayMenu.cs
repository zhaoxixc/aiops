using System;
using System.Drawing;
using System.Runtime.InteropServices;

namespace WindowsAIAssistant.Native
{
    /// <summary>
    /// Windows 原生托盘右键菜单（CreatePopupMenu + TrackPopupMenuEx），
    /// 与 Tk 版管理端 app/desktop/tray.py 走同一套系统菜单，外观随 Windows 主题。
    /// </summary>
    internal static class NativeTrayMenu
    {
        private const uint MF_STRING = 0x00000000, MF_SEPARATOR = 0x00000800;
        private const uint TPM_RIGHTBUTTON = 0x0002, TPM_RETURNCMD = 0x0100, TPM_TOPALIGN = 0x0000;
        private const uint CMD_OPEN = 1001, CMD_HELP = 1003, CMD_ABOUT = 1004, CMD_EXIT = 1002;
        private const uint WM_NULL = 0x0000;

        internal static readonly string[] ItemTexts = new[] { "打开主界面", "帮助", "关于", "退出" };

        internal static string ActionFor(uint cmd)
        {
            if (cmd == CMD_OPEN) return "open";
            if (cmd == CMD_HELP) return "help";
            if (cmd == CMD_ABOUT) return "about";
            if (cmd == CMD_EXIT) return "exit";
            return "";
        }

        [DllImport("user32.dll")]
        private static extern IntPtr CreatePopupMenu();

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern bool AppendMenuW(IntPtr hMenu, uint uFlags, UIntPtr uIDNewItem, string lpNewItem);

        [DllImport("user32.dll")]
        private static extern bool SetMenuDefaultItem(IntPtr hMenu, uint uItem, uint fByPos);

        [DllImport("user32.dll")]
        private static extern uint TrackPopupMenuEx(IntPtr hMenu, uint uFlags, int x, int y, IntPtr hwnd, IntPtr lptpm);

        [DllImport("user32.dll")]
        private static extern bool DestroyMenu(IntPtr hMenu);

        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr hWnd);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern bool PostMessageW(IntPtr hWnd, uint Msg, IntPtr wParam, IntPtr lParam);

        internal static string Show(IntPtr owner, Point screenPoint)
        {
            IntPtr hmenu = CreatePopupMenu();
            if (hmenu == IntPtr.Zero) return "";
            try
            {
                AppendMenuW(hmenu, MF_STRING, new UIntPtr(CMD_OPEN), ItemTexts[0]);
                SetMenuDefaultItem(hmenu, CMD_OPEN, 0);
                AppendMenuW(hmenu, MF_SEPARATOR, UIntPtr.Zero, null);
                AppendMenuW(hmenu, MF_STRING, new UIntPtr(CMD_HELP), ItemTexts[1]);
                AppendMenuW(hmenu, MF_STRING, new UIntPtr(CMD_ABOUT), ItemTexts[2]);
                AppendMenuW(hmenu, MF_SEPARATOR, UIntPtr.Zero, null);
                AppendMenuW(hmenu, MF_STRING, new UIntPtr(CMD_EXIT), ItemTexts[3]);
                SetForegroundWindow(owner);
                uint cmd = TrackPopupMenuEx(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_TOPALIGN,
                    screenPoint.X, screenPoint.Y, owner, IntPtr.Zero);
                PostMessageW(owner, WM_NULL, IntPtr.Zero, IntPtr.Zero);
                return ActionFor(cmd);
            }
            catch
            {
                return "";
            }
            finally
            {
                if (hmenu != IntPtr.Zero) DestroyMenu(hmenu);
            }
        }
    }
}
