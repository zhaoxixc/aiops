"""读取 Windows 剪贴板中的文件列表（CF_HDROP，资源管理器里 Ctrl+C 复制的文件）。

纯标准库 ctypes 实现，供桌面端 Ctrl+V 粘贴上传图片/文档使用：
- 剪贴板里有文件（CF_HDROP）时返回本机文件路径列表；
- 没有文件或剪贴板被占用时返回空列表（调用方可继续尝试剪贴板图片或普通文本粘贴）。
"""
from __future__ import annotations

import ctypes
import os
import time

CF_HDROP = 15
_IS_WINDOWS = os.name == "nt"

if _IS_WINDOWS:
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    _user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = wintypes.HANDLE

    _shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    _shell32.DragQueryFileW.restype = wintypes.UINT
else:  # pragma: no cover - 非 Windows 环境仅用于导入
    _user32 = _shell32 = None


def _open_clipboard(retries: int = 8, delay: float = 0.03) -> bool:
    for _ in range(max(1, retries)):
        if _user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def read_clipboard_files() -> list[str]:
    """返回剪贴板里复制的文件路径列表（CF_HDROP）；没有文件/失败时返回 []。"""
    if not _IS_WINDOWS:
        return []
    try:
        if not _user32.IsClipboardFormatAvailable(CF_HDROP):
            return []
        if not _open_clipboard():
            return []
        try:
            handle = _user32.GetClipboardData(CF_HDROP)
            if not handle:
                return []
            count = int(_shell32.DragQueryFileW(handle, 0xFFFFFFFF, None, 0))
            if count <= 0:
                return []
            paths: list[str] = []
            size = 32768
            buf = ctypes.create_unicode_buffer(size)
            for idx in range(count):
                n = int(_shell32.DragQueryFileW(handle, idx, buf, size))
                if n > 0 and buf.value:
                    paths.append(buf.value)
            return paths
        finally:
            try:
                _user32.CloseClipboard()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return []
