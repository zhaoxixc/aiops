"""Shared helpers for native Windows UI regression tests (window lookup, process tree, memory sampling)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import hashlib
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
user32 = ctypes.windll.user32


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(predicate, timeout=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if predicate():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)
    return False


def wait_port(port, timeout=45):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def wait_port_closed(port, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                time.sleep(0.15)
        except OSError:
            return True
    return False


def kill_tree(proc):
    if proc is None:
        return
    try:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=20, creationflags=0x08000000)
        try:
            proc.wait(timeout=8)
        except Exception:
            pass
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def list_windows():
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, 512)
            rect = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            out.append((hwnd, buf.value.strip(), rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top))
        return True

    user32.EnumWindows(cb, 0)
    return out


def _user32_typed():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.PostMessageW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    u.PostMessageW.restype = wt.BOOL
    u.IsWindowVisible.argtypes = [wt.HWND]
    u.IsWindowVisible.restype = wt.BOOL
    u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.GetClassNameW.restype = ctypes.c_int
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.GetWindowThreadProcessId.restype = wt.DWORD
    u.EnumWindows.argtypes = [ctypes.c_void_p, wt.LPARAM]
    u.EnumWindows.restype = wt.BOOL
    u.IsZoomed.argtypes = [wt.HWND]
    u.IsZoomed.restype = wt.BOOL
    u.IsIconic.argtypes = [wt.HWND]
    u.IsIconic.restype = wt.BOOL
    return u


def _wait_until(fn, timeout=6.0, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(step)
    return False


def _window_pid(hwnd):
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def wait_title(title, timeout=8.0, root_pid=None):
    end = time.time() + timeout
    while time.time() < end:
        pids = _descendant_pids(root_pid) if root_pid else None
        for win in list_windows():
            if win[1] == title and (pids is None or _window_pid(win[0]) in pids):
                return win
        time.sleep(0.2)
    return None


def open_tray_dialog(u, tray_hwnd, cmd, title, timeout=8.0, root_pid=None):
    if tray_hwnd:
        u.PostMessageW(tray_hwnd, 0x0111, int(cmd), 0)
    dlg = wait_title(title, timeout, root_pid=root_pid)
    if dlg is not None:
        u.PostMessageW(dlg[0], 0x0010, 0, 0)
        _wait_until(lambda: not u.IsWindowVisible(dlg[0]), 4.0)
        time.sleep(0.2)
    return dlg


def _descendant_pids(root_pid):
    """PyInstaller onefile 会由引导进程再派生真正运行界面的子进程：这里取出整棵进程树的 PID。"""
    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
            ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
            ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32FirstW.restype = wt.BOOL
    k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.restype = wt.BOOL
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.CloseHandle.restype = wt.BOOL
    pids = {int(root_pid)}
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or int(snap) == -1:
        return pids
    try:
        entries = []
        ent = PROCESSENTRY32W()
        ent.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(ent))
        while ok:
            entries.append((int(ent.th32ProcessID), int(ent.th32ParentProcessID)))
            ok = k32.Process32NextW(snap, ctypes.byref(ent))
        changed = True
        while changed:
            changed = False
            for pid, ppid in entries:
                if ppid in pids and pid not in pids:
                    pids.add(pid)
                    changed = True
    finally:
        k32.CloseHandle(snap)
    return pids


def find_tray_window(root_pid, timeout=8.0):
    """在进程树里查找系统托盘隐藏窗口（类名 WindowsAIAssistantTray_<pid>_<n>）。"""
    u = _user32_typed()
    end = time.time() + timeout
    while time.time() < end:
        pids = _descendant_pids(root_pid)
        found = []

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def cb(hwnd, lparam):
            pid = wt.DWORD(0)
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) in pids:
                buf = ctypes.create_unicode_buffer(128)
                if u.GetClassNameW(hwnd, buf, 128) and buf.value.startswith("WindowsAIAssistantTray_"):
                    found.append(int(hwnd))
                    return False
            return True

        u.EnumWindows(ctypes.cast(cb, ctypes.c_void_p), 0)
        if found:
            return found[0]
        time.sleep(0.2)
    return 0


def wait_window(predicate, timeout=60, root_pid=None):
    end = time.time() + timeout
    while time.time() < end:
        pids = _descendant_pids(root_pid) if root_pid else None
        for hwnd, title, x, y, w, h in list_windows():
            if w > 500 and predicate(title, w, h) and (pids is None or _window_pid(hwnd) in pids):
                return hwnd, title, x, y, w, h
        time.sleep(0.35)
    return None


class MemoryCounters(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
            "PrivateUsage", "PrivateWorkingSetSize", "SharedCommitUsage")]


def memory_sample(pid):
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    get_memory = ctypes.WinDLL("psapi").GetProcessMemoryInfo
    get_memory.argtypes = [wt.HANDLE, ctypes.POINTER(MemoryCounters), wt.DWORD]
    processes = []
    for child in sorted(_descendant_pids(pid)):
        handle = kernel.OpenProcess(0x1000, False, child)
        if not handle:
            continue
        try:
            counters = MemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            private_resident = bool(get_memory(handle, ctypes.byref(counters), counters.cb))
            if not private_resident:
                counters.cb = MemoryCounters.PrivateWorkingSetSize.offset
                if not get_memory(handle, ctypes.byref(counters), counters.cb):
                    continue
            name = ctypes.create_unicode_buffer(1024)
            length = wt.DWORD(len(name))
            kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(length))
            processes.append({"pid": child, "name": Path(name.value).name,
                              "working_set_mib": round(counters.WorkingSetSize / 1048576, 1),
                              "private_commit_mib": round(counters.PrivateUsage / 1048576, 1),
                              "private_working_set_mib": round(counters.PrivateWorkingSetSize / 1048576, 1) if private_resident else None})
        finally:
            kernel.CloseHandle(handle)
    totals = {}
    for key in ("working_set_mib", "private_commit_mib", "private_working_set_mib"):
        if processes and all(p[key] is not None for p in processes):
            totals[key] = round(sum(p[key] for p in processes), 1)
    return {**totals, "processes": processes}


def make_image(path: Path, number: int):
    from PIL import Image, ImageDraw
    with Image.new("RGB", (3840, 2160), (17 + number * 7, 81, 102)) as img:
        draw = ImageDraw.Draw(img)
        for offset in range(0, 3840, 48):
            draw.rectangle((offset, 0, offset + 22, 2160), fill=(number * 13 % 256, offset % 256, 210))
        draw.text((120, 120), f"Full resolution test {number}", fill="white")
        img.save(path)


def hashes(directory: Path):
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in directory.rglob("*") if p.is_file() and not p.is_symlink()}
