"""Windows 系统托盘图标（通知区域 / 隐藏图标区）——纯标准库 ctypes，无第三方依赖。

实现方式：
- 在独立线程创建隐藏 Win32 窗口，接收托盘回调消息（Shell_NotifyIconW）；
- 左键单击/双击托盘图标 → on_open 回调；右键 → 原生弹出菜单（打开主界面 / 退出）；
- 支持气泡提示（notify）、更新提示文字（set_tooltip）；
- 监听 Explorer 的 TaskbarCreated 广播，资源管理器重启后自动重新添加图标；
- destroy() 删除托盘图标并退出消息循环（幂等，可在 root <Destroy> 中调用）。

注意：回调 on_open / on_exit 在托盘线程里执行，调用方应只做线程安全操作（如往 queue.Queue 放任务）。
"""
from __future__ import annotations

import os
import threading
import time

_IS_WINDOWS = os.name == "nt"

CMD_OPEN = 1001
CMD_EXIT = 1002
CMD_HELP = 1003
CMD_ABOUT = 1004

if _IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    WM_NULL = 0x0000
    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_COMMAND = 0x0111
    WM_CONTEXTMENU = 0x007B
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    NIN_SELECT = 0x0400
    NIN_KEYSELECT = 0x0401
    WM_APP = 0x8000
    HWND_BROADCAST = 0xFFFF

    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800
    TPM_RIGHTBUTTON = 0x0002
    TPM_TOPALIGN = 0x0000
    TPM_RETURNCMD = 0x0100

    NIM_ADD = 0
    NIM_MODIFY = 1
    NIM_DELETE = 2
    NIF_MESSAGE = 0x0001
    NIF_ICON = 0x0002
    NIF_TIP = 0x0004
    NIF_INFO = 0x0010
    NIIF_INFO = 0x0001
    NIIF_RESPECT_QUIET_TIME = 0x0080

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    SM_CXSMICON = 49
    SM_CYSMICON = 50

    _CB_MSG = WM_APP + 0x51
    _WM_SHOW_NOTIFY = WM_APP + 0x52
    _WM_REFRESH = WM_APP + 0x53

    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", _GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]

    class _WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class _MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", WPARAM),
            ("lParam", LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
        ]

    _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    _user32.DefWindowProcW.restype = LRESULT
    _user32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
    _user32.RegisterClassW.restype = wintypes.ATOM
    _user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    _user32.UnregisterClassW.restype = wintypes.BOOL
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None
    _user32.GetMessageW.argtypes = [ctypes.POINTER(_MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = ctypes.c_int
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(_MSG)]
    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(_MSG)]
    _user32.DispatchMessageW.restype = LRESULT
    _user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterWindowMessageW.restype = wintypes.UINT
    _user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    _user32.LoadImageW.restype = wintypes.HANDLE
    _user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    _user32.LoadIconW.restype = wintypes.HICON
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.CreatePopupMenu.argtypes = []
    _user32.CreatePopupMenu.restype = wintypes.HMENU
    _user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    _user32.AppendMenuW.restype = wintypes.BOOL
    _user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    _user32.SetMenuDefaultItem.restype = wintypes.BOOL
    _user32.TrackPopupMenuEx.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
    ]
    _user32.TrackPopupMenuEx.restype = ctypes.c_int
    _user32.DestroyMenu.argtypes = [wintypes.HMENU]
    _user32.DestroyMenu.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
    _shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    _TASKBAR_CREATED = int(_user32.RegisterWindowMessageW("TaskbarCreated") or 0)
    # 自定义广播消息：控制端已在运行（可能收纳在托盘）时再次启动，广播唤起已有窗口
    _WM_SHOW_EXISTING = int(_user32.RegisterWindowMessageW("WindowsAIAssistant_ShowWindow") or 0)
    _SERIAL = 0
    _SERIAL_LOCK = threading.Lock()


def _next_serial() -> int:
    global _SERIAL
    with _SERIAL_LOCK:
        _SERIAL += 1
        return _SERIAL


def broadcast_show_existing() -> bool:
    """向所有顶层窗口广播「唤起已有实例」消息（托盘隐藏窗口收到后会恢复主界面）。"""
    if not _IS_WINDOWS or not _WM_SHOW_EXISTING:
        return False
    try:
        return bool(_user32.PostMessageW(wintypes.HWND(HWND_BROADCAST), _WM_SHOW_EXISTING, 0, 0))
    except Exception:  # noqa: BLE001
        return False


class TrayIcon:
    """系统托盘图标。创建后调用 start() 启动托盘线程；用完调用 destroy() 移除图标。"""

    def __init__(self, *, tooltip: str = "Windows AI助手", icon_path: str | None = None,
                 open_text: str = "打开主界面", help_text: str = "帮助", about_text: str = "关于",
                 exit_text: str = "退出", on_open=None, on_help=None, on_about=None, on_exit=None,
                 on_menu=None, hint_title: str = "", hint_text: str = ""):
        self.tooltip = str(tooltip or "Windows AI助手")[:127]
        self.icon_path = icon_path or ""
        self.open_text = str(open_text or "打开主界面")
        self.help_text = str(help_text or "帮助")
        self.about_text = str(about_text or "关于")
        self.exit_text = str(exit_text or "退出")
        self.on_open = on_open
        self.on_help = on_help
        self.on_about = on_about
        self.on_exit = on_exit
        # 右键菜单回调 on_menu(x, y)：提供时由界面线程弹出与管理端风格一致的自绘菜单；
        # 未提供时退回原生 TrackPopupMenuEx（兼容旧控制端）。
        self.on_menu = on_menu
        self.hint_title = str(hint_title or self.tooltip)[:63]
        self.hint_text = str(hint_text or "")[:255]
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._hwnd = 0
        self._added = False
        self._stopped = False
        self._hicon = 0
        self._hinst = 0
        self._class_name = f"WindowsAIAssistantTray_{os.getpid()}_{_next_serial()}"
        self._wndproc = None
        self._last_menu_ts = 0.0
        self._lock = threading.Lock()
        self._pending_tip: str | None = None
        self._pending_notify: tuple[str, str] | None = None
        self._last_error = ""

    # ------------------------------------------------------------ 对外接口
    @property
    def window_handle(self) -> int:
        return int(self._hwnd or 0)

    @property
    def is_visible(self) -> bool:
        return bool(self._added)

    @property
    def last_error(self) -> str:
        return self._last_error

    def start(self) -> bool:
        """启动托盘线程并添加图标（非阻塞，最多等待 ready 事件）。"""
        if not _IS_WINDOWS:
            return False
        if self._thread is not None and self._thread.is_alive():
            return self._ready.wait(2.0) and bool(self._added)
        self._stopped = False
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="itexe-tray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return bool(self._added)

    def wait_ready(self, timeout: float = 3.0) -> bool:
        self._ready.wait(timeout=timeout)
        return bool(self._added)

    def set_tooltip(self, text: str):
        """更新鼠标悬停提示文字（线程安全）。"""
        text = str(text or self.tooltip)[:127]
        self.tooltip = text
        with self._lock:
            self._pending_tip = text
        if _IS_WINDOWS and self._hwnd:
            try:
                _user32.PostMessageW(wintypes.HWND(self._hwnd), _WM_REFRESH, 0, 0)
            except Exception:  # noqa: BLE001
                pass

    def notify(self, title: str, message: str):
        """在通知区域弹出气泡提示（线程安全；图标未添加成功时忽略）。"""
        with self._lock:
            self._pending_notify = (str(title or self.tooltip)[:63], str(message or "")[:255])
        if _IS_WINDOWS and self._hwnd:
            try:
                _user32.PostMessageW(wintypes.HWND(self._hwnd), _WM_SHOW_NOTIFY, 0, 0)
            except Exception:  # noqa: BLE001
                pass

    def post_command(self, cmd: int):
        """向托盘窗口投递菜单命令（CMD_OPEN / CMD_HELP / CMD_ABOUT / CMD_EXIT）；主要用于自动化测试。"""
        if not _IS_WINDOWS or not self._hwnd:
            return False
        try:
            return bool(_user32.PostMessageW(wintypes.HWND(self._hwnd), WM_COMMAND, int(cmd), 0))
        except Exception:  # noqa: BLE001
            return False

    def destroy(self):
        """删除托盘图标并退出托盘线程（幂等）。"""
        if not _IS_WINDOWS:
            return
        self._stopped = True
        hwnd = self._hwnd
        if hwnd:
            try:
                _user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
            except Exception:  # noqa: BLE001
                pass
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)
        self._thread = None
        if self._added and hwnd:
            # 兜底：窗口线程未能及时清理时直接删除图标
            try:
                nid = self._make_nid(hwnd)
                _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:  # noqa: BLE001
                pass
            self._added = False
        self._hwnd = 0

    # ------------------------------------------------------------ 托盘线程
    def _run(self):
        try:
            self._hinst = int(_kernel32.GetModuleHandleW(None) or 0)
            self._wndproc = WNDPROC(self._wnd_proc)
            wc = _WNDCLASSW()
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = self._hinst or None
            wc.lpszClassName = self._class_name
            _user32.RegisterClassW(ctypes.byref(wc))
            hwnd = _user32.CreateWindowExW(
                0, self._class_name, "WindowsAIAssistantTray", 0, 0, 0, 0, 0,
                None, None, self._hinst or None, None,
            )
            if not hwnd:
                self._last_error = f"CreateWindowExW 失败：{ctypes.get_last_error()}"
                return
            self._hwnd = int(hwnd)
            self._load_icon()
            self._add_icon()
            self._ready.set()
            msg = _MSG()
            while True:
                r = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r == 0 or r == -1:
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # noqa: BLE001
            self._last_error = str(exc)
        finally:
            self._ready.set()
            try:
                if self._hinst:
                    _user32.UnregisterClassW(self._class_name, self._hinst or None)
            except Exception:  # noqa: BLE001
                pass

    def _load_icon(self):
        try:
            cx = int(_user32.GetSystemMetrics(SM_CXSMICON) or 16)
            cy = int(_user32.GetSystemMetrics(SM_CYSMICON) or 16)
            hicon = 0
            if self.icon_path and os.path.isfile(self.icon_path):
                hicon = int(_user32.LoadImageW(None, self.icon_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE) or 0)
            if not hicon:
                hicon = int(_user32.LoadIconW(None, ctypes.c_void_p(32512)) or 0)  # IDI_APPLICATION
            self._hicon = hicon
        except Exception:  # noqa: BLE001
            self._hicon = 0

    def _make_nid(self, hwnd: int | None = None):
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd if hwnd is not None else self._hwnd
        nid.uID = 1
        return nid

    def _add_icon(self) -> bool:
        if self._stopped or not self._hwnd:
            return False
        for attempt in range(4):
            nid = self._make_nid()
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = _CB_MSG
            nid.hIcon = self._hicon or None
            nid.szTip = self.tooltip
            if _shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                self._added = True
                # 若启动时就有待显示的气泡提示，补发一次
                self._do_notify()
                return True
            time.sleep(0.12 * (attempt + 1))
        self._last_error = "Shell_NotifyIconW(NIM_ADD) 失败"
        return False

    def _delete_icon(self):
        if self._added and self._hwnd:
            try:
                nid = self._make_nid()
                _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:  # noqa: BLE001
                pass
        self._added = False

    def _do_notify(self):
        with self._lock:
            payload = self._pending_notify
            self._pending_notify = None
        if not payload or not self._added or not self._hwnd:
            return
        title, message = payload
        try:
            nid = self._make_nid()
            nid.uFlags = NIF_INFO
            nid.szInfoTitle = title
            nid.szInfo = message
            nid.dwInfoFlags = NIIF_INFO | NIIF_RESPECT_QUIET_TIME
            _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:  # noqa: BLE001
            pass

    def _refresh_tip(self):
        with self._lock:
            tip = self._pending_tip
            self._pending_tip = None
        if not self._added or not self._hwnd:
            return
        try:
            nid = self._make_nid()
            nid.uFlags = NIF_TIP
            nid.szTip = (tip if tip is not None else self.tooltip)[:127]
            _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:  # noqa: BLE001
            pass

    def _invoke(self, cb, *args):
        if cb is None:
            return
        try:
            cb(*args)
        except Exception:  # noqa: BLE001
            pass

    def _show_menu(self, hwnd: int):
        try:
            pt = wintypes.POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            if self.on_menu is not None:
                self._invoke(self.on_menu, int(pt.x), int(pt.y))
                return
            hmenu = _user32.CreatePopupMenu()
            if not hmenu:
                return
            _user32.AppendMenuW(hmenu, MF_STRING, CMD_OPEN, self.open_text)
            _user32.SetMenuDefaultItem(hmenu, CMD_OPEN, 0)
            _user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(hmenu, MF_STRING, CMD_HELP, self.help_text)
            _user32.AppendMenuW(hmenu, MF_STRING, CMD_ABOUT, self.about_text)
            _user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(hmenu, MF_STRING, CMD_EXIT, self.exit_text)
            _user32.SetForegroundWindow(wintypes.HWND(hwnd))
            cmd = int(_user32.TrackPopupMenuEx(
                hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_TOPALIGN,
                int(pt.x), int(pt.y), wintypes.HWND(hwnd), None,
            ))
            _user32.PostMessageW(wintypes.HWND(hwnd), WM_NULL, 0, 0)
            _user32.DestroyMenu(hmenu)
            if cmd == CMD_OPEN:
                self._invoke(self.on_open)
            elif cmd == CMD_HELP:
                self._invoke(self.on_help)
            elif cmd == CMD_ABOUT:
                self._invoke(self.on_about)
            elif cmd == CMD_EXIT:
                self._invoke(self.on_exit)
        except Exception:  # noqa: BLE001
            pass

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == _CB_MSG:
                event = int(lparam) & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK, NIN_SELECT, NIN_KEYSELECT):
                    self._invoke(self.on_open)
                elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    now = time.monotonic()
                    if now - self._last_menu_ts >= 0.35:
                        self._last_menu_ts = now
                        self._show_menu(int(hwnd))
                return 0
            if msg == WM_COMMAND:
                cmd = int(wparam) & 0xFFFF
                if cmd == CMD_OPEN:
                    self._invoke(self.on_open)
                    return 0
                if cmd == CMD_HELP:
                    self._invoke(self.on_help)
                    return 0
                if cmd == CMD_ABOUT:
                    self._invoke(self.on_about)
                    return 0
                if cmd == CMD_EXIT:
                    self._invoke(self.on_exit)
                    return 0
            elif msg == _WM_SHOW_NOTIFY:
                self._do_notify()
                return 0
            elif msg == _WM_REFRESH:
                self._refresh_tip()
                return 0
            elif _WM_SHOW_EXISTING and msg == _WM_SHOW_EXISTING:
                # 二次启动广播：唤起已收纳到托盘的主窗口
                self._invoke(self.on_open)
                return 0
            elif _TASKBAR_CREATED and msg == _TASKBAR_CREATED:
                # 资源管理器（Explorer）重启后托盘图标会消失，这里重新添加
                self._added = False
                self._add_icon()
                return 0
            elif msg == WM_CLOSE:
                _user32.DestroyWindow(wintypes.HWND(hwnd))
                return 0
            elif msg == WM_DESTROY:
                self._delete_icon()
                _user32.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001
            pass
        try:
            return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        except Exception:  # noqa: BLE001
            return 0
