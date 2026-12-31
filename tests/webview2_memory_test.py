"""Measure the installed manager's resident and private memory in normal use."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import tempfile
import time
from ctypes import wintypes as wt
from pathlib import Path

import exe_test as native
from webview2_test import HOST, ROOT, wait_for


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
    for child in sorted(native._descendant_pids(pid)):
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


def run():
    with tempfile.TemporaryDirectory(prefix="itexe_memory_", ignore_cleanup_errors=True) as directory:
        folder = Path(directory)
        metrics = folder / "startup.json"
        env = os.environ.copy()
        env.update(ITEXE_DATA_DIR=str(folder), ITEXE_ALLOW_MULTI="1", ITEXE_STARTUP_LOG=str(metrics))
        begin = time.perf_counter()
        host = subprocess.Popen([str(HOST), "--allow-multi"], cwd=HOST.parent, env=env)
        try:
            assert wait_for(metrics.exists, 35)
            result = {"startup_ms": round((time.perf_counter() - begin) * 1000)}
            win = native.wait_window(lambda title, w, h: title == "Windows AI助手-管理端", 10, host.pid)
            assert win
            hwnd = win[0]
            user32 = native._user32_typed()
            time.sleep(3)
            result["active"] = memory_sample(host.pid)
            print("active", result["active"], flush=True)
            user32.PostMessageW(hwnd, 0x0112, 0xF020, 0)
            assert wait_for(lambda: bool(user32.IsIconic(hwnd)), 5)
            time.sleep(20)
            result["minimized_20s"] = memory_sample(host.pid)
            print("minimized_20s", result["minimized_20s"], flush=True)
            begin = time.perf_counter()
            user32.PostMessageW(hwnd, 0x0112, 0xF120, 0)
            assert wait_for(lambda: not user32.IsIconic(hwnd) and user32.IsWindowVisible(hwnd), 5)
            value = ctypes.c_size_t()
            assert native.user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, 3000, ctypes.byref(value))
            result["restore_ms"] = round((time.perf_counter() - begin) * 1000)
            time.sleep(3)
            result["restored"] = memory_sample(host.pid)
            print("restored", result["restored"], flush=True)
            return result
        finally:
            native.kill_tree(host)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=("before", "after"))
    args = parser.parse_args()
    result = run()
    path = ROOT / "build" / f"webview2-memory-{args.label}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
