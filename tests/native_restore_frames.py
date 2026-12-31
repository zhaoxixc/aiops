"""Capture each visible desktop frame during native minimize/restore transitions."""
from __future__ import annotations

import argparse
import ctypes as ct
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time
import tkinter as tk
from ctypes import wintypes as wt
from pathlib import Path

import numpy as np
from PIL import Image

import exe_test as native
from webview2_memory_test import memory_sample
from webview2_test import wait_for

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dist" / "原生管理端"
BACKGROUND = np.array([182, 214, 241], dtype=np.int16)


class ScreenSampler:
    def __init__(self, area):
        self.area = area
        self.width, self.height = 320, 200
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.gdi = ct.WinDLL("gdi32", use_last_error=True)
        self.user.GetDC.argtypes = [wt.HWND]
        self.user.GetDC.restype = wt.HDC
        self.user.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
        self.gdi.CreateCompatibleDC.argtypes = [wt.HDC]
        self.gdi.CreateCompatibleDC.restype = wt.HDC
        self.gdi.CreateDIBSection.argtypes = [wt.HDC, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD]
        self.gdi.CreateDIBSection.restype = wt.HBITMAP
        self.gdi.SelectObject.argtypes = [wt.HDC, wt.HANDLE]
        self.gdi.SelectObject.restype = wt.HANDLE
        self.gdi.DeleteObject.argtypes = [wt.HANDLE]
        self.gdi.DeleteDC.argtypes = [wt.HDC]
        self.gdi.SetStretchBltMode.argtypes = [wt.HDC, ct.c_int]
        self.gdi.StretchBlt.argtypes = [wt.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.DWORD]
        self.screen = self.user.GetDC(None)
        self.dc = self.gdi.CreateCompatibleDC(self.screen)
        header = (ct.c_uint32 * 10)(40, self.width, -self.height & 0xffffffff, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
        self.bits = ct.c_void_p()
        self.bitmap = self.gdi.CreateDIBSection(self.dc, ct.byref(header), 0, ct.byref(self.bits), None, 0)
        assert self.screen and self.dc and self.bitmap and self.bits.value
        self.old = self.gdi.SelectObject(self.dc, self.bitmap)
        self.gdi.SetStretchBltMode(self.dc, 3)
        self.buffer = (ct.c_ubyte * (self.width * self.height * 4)).from_address(self.bits.value)

    def grab(self):
        x, y, w, h = self.area
        assert self.gdi.StretchBlt(self.dc, 0, 0, self.width, self.height, self.screen, x, y, w, h, 0x40CC0020)
        self.gdi.GdiFlush()
        return np.ctypeslib.as_array(self.buffer).reshape(self.height, self.width, 4)[:, :, 2::-1].copy()

    def close(self):
        self.gdi.SelectObject(self.dc, self.old)
        self.gdi.DeleteObject(self.bitmap)
        self.gdi.DeleteDC(self.dc)
        self.user.ReleaseDC(None, self.screen)


def run(label, cycles, maximized, tray, covered):
    exe = APP / ("Windows AI助手-管理端-v3.0.1-baseline.exe" if label == "before" else "Windows AI助手-管理端.exe")
    staged = label == "before" and not exe.exists()
    if staged:
        shutil.copy2(ROOT / "build" / exe.name, exe)
    with tempfile.TemporaryDirectory(prefix="itexe_frames_", ignore_cleanup_errors=True) as temp:
        folder = Path(temp)
        metrics = folder / "startup.json"
        env = dict(os.environ, ITEXE_DATA_DIR=str(folder), ITEXE_ALLOW_MULTI="1", ITEXE_STARTUP_LOG=str(metrics))
        process = subprocess.Popen([str(exe), "--allow-multi"], env=env, cwd=APP)
        backdrop = sampler = None
        try:
            assert wait_for(metrics.exists, 35)
            win = native.wait_window(lambda t, w, h: t == "Windows AI助手-管理端", 10, process.pid)
            assert win
            hwnd = win[0]
            u = native._user32_typed()
            u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT]
            u.GetClientRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
            u.ClientToScreen.argtypes = [wt.HWND, ct.POINTER(wt.POINT)]
            u.ShowWindowAsync.argtypes = [wt.HWND, ct.c_int]
            u.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
            show_message = u.RegisterWindowMessageW("WindowsAIAssistant_ShowWindow")
            if maximized:
                u.PostMessageW(hwnd, 0x0112, 0xF030, 0)
                assert native._wait_until(lambda: u.IsZoomed(hwnd), 5)
            time.sleep(.2)
            rect = wt.RECT(); pt = wt.POINT()
            u.GetClientRect(hwnd, ct.byref(rect)); u.ClientToScreen(hwnd, ct.byref(pt))
            area = pt.x, pt.y, rect.right, rect.bottom
            # Known light background prevents desktop wallpaper or another black window
            # from being mistaken for a black application frame while restoring.
            backdrop = tk.Tk()
            backdrop.overrideredirect(True)
            backdrop.configure(bg="#b6d6f1")
            backdrop.geometry(f"{rect.right}x{rect.bottom}+{pt.x}+{pt.y}")
            backdrop.attributes("-topmost", True)
            backdrop.update()
            sampler = ScreenSampler(area)
            for _ in range(4):
                # Explicitly reinsert the test HWND above an already-topmost backdrop.
                u.SetWindowPos(hwnd, ct.c_void_p(-2), 0, 0, 0, 0, 0x0043)
                u.SetWindowPos(hwnd, ct.c_void_p(-1), 0, 0, 0, 0, 0x0043)
                time.sleep(.25)
                ref = sampler.grab().astype(np.int16)
                if (np.abs(ref - BACKGROUND).max(axis=2) < 5).mean() < .1:
                    break
            bright = ref.min(axis=2) > 150
            assert bright.mean() > .55, "真实窗口不可见，无法验证画面"
            assert (np.abs(ref - BACKGROUND).max(axis=2) < 5).mean() < .1, "采样的是背景而非管理端"
            rows = []
            suffix = "covered" if covered else "tray" if tray else "max" if maximized else "normal"
            for attempt in range(cycles):
                if covered:
                    backdrop.lift()
                    backdrop.update()
                elif tray:
                    u.PostMessageW(hwnd, 0x0112, 0xF060, 0)
                    assert native._wait_until(lambda: not u.IsWindowVisible(hwnd), 5, .005)
                else:
                    u.PostMessageW(hwnd, 0x0112, 0xF020, 0)
                    assert native._wait_until(lambda: u.IsIconic(hwnd), 5, .005)
                time.sleep(.18)
                backdrop.update_idletasks()
                bg = sampler.grab().astype(np.int16)
                assert (np.abs(bg - BACKGROUND).max(axis=2) < 10).mean() > .95, "测试背景未显示"
                start = time.perf_counter()
                # Exercise both a taskbar-style system command and the Win32 show API.
                mode = "covered" if covered else "tray" if tray else "syscommand" if attempt % 2 == 0 else "showwindow"
                if covered:
                    u.SetWindowPos(hwnd, ct.c_void_p(-1), 0, 0, 0, 0, 0x4043)
                elif tray:
                    u.PostMessageW(hwnd, show_message, 0, 0)
                elif mode == "syscommand":
                    u.PostMessageW(hwnd, 0x0112, 0xF120, 0)
                else:
                    u.ShowWindowAsync(hwnd, 9)
                frames, black_image, first_ready = [], None, None
                while time.perf_counter() - start < .65:
                    pixels = sampler.grab().astype(np.int16)
                    ms = round((time.perf_counter() - start) * 1000, 1)
                    black = float((pixels.max(axis=2)[bright] < 25).mean())
                    background = float((np.abs(pixels - BACKGROUND).max(axis=2) < 10).mean())
                    agreement = float((np.abs(pixels - ref).max(axis=2) < 35).mean())
                    if first_ready is None and agreement > .95:
                        first_ready = ms
                    if black > .02 and black_image is None:
                        black_image = pixels.astype(np.uint8)
                    frames.append([ms, round(black, 4), round(background, 4), round(agreement, 4)])
                    time.sleep(.002)
                assert not u.IsIconic(hwnd) and u.IsWindowVisible(hwnd), "未恢复窗口"
                assert bool(u.IsZoomed(hwnd)) == maximized, "恢复后窗口尺寸状态改变"
                assert first_ready is not None, "恢复后画面未完整呈现"
                peak = max(f[1] for f in frames)
                row = {"mode": mode, "ready_ms": first_ready, "max_black_fraction": peak, "frames": frames}
                rows.append(row)
                if black_image is not None:
                    Image.fromarray(black_image).save(ROOT / "build" / f"restore-frames-{label}-{suffix}-black-{attempt+1}.png")
                print(f"{label} {suffix} {attempt+1}: {mode} ready={first_ready:.1f}ms black={peak:.4f} samples={len(frames)}", flush=True)
            result = {"startup": json.loads(metrics.read_text()), "memory": memory_sample(process.pid), "cycles": rows,
                      "median_ready_ms": statistics.median(r["ready_ms"] for r in rows), "sample_count": sum(len(r["frames"]) for r in rows)}
            (ROOT / "build" / f"restore-frames-{label}-{suffix}.json").write_text(json.dumps(result), encoding="utf-8")
            print("SUMMARY", result["median_ready_ms"], result["sample_count"], result["memory"]["working_set_mib"], flush=True)
            if label == "after":
                assert all(r["max_black_fraction"] <= .02 for r in rows), "恢复过程中采样到黑色画面"
        finally:
            if sampler: sampler.close()
            if backdrop: backdrop.destroy()
            native.kill_tree(process)
            if staged: exe.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=("before", "after"))
    parser.add_argument("--cycles", type=int, default=20)
    parser.add_argument("--maximized", action="store_true")
    parser.add_argument("--tray", action="store_true")
    parser.add_argument("--covered", action="store_true")
    args = parser.parse_args()
    run(args.label, args.cycles, args.maximized, args.tray, args.covered)
