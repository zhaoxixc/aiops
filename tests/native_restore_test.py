"""Sample the actual app client area across repeated taskbar-style restores."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes as wt
from pathlib import Path

from PIL import ImageGrab

import exe_test as native
from webview2_memory_test import memory_sample
from webview2_test import wait_for

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dist" / "原生管理端"


def sample_pixels(image):
    im = image.convert("RGB").resize((160, 100))
    return list(im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata())


def run(label, cycles):
    exe = APP / ("Windows AI助手-管理端-v3.0-baseline.exe" if label == "before" else "Windows AI助手-管理端.exe")
    staged_baseline = label == "before" and not exe.exists()
    if staged_baseline:
        shutil.copy2(ROOT / "build" / exe.name, exe)
    with tempfile.TemporaryDirectory(prefix="itexe_restore_", ignore_cleanup_errors=True) as d:
        folder = Path(d)
        metrics = folder / "startup.json"
        env = os.environ.copy()
        env.update(ITEXE_DATA_DIR=str(folder), ITEXE_ALLOW_MULTI="1", ITEXE_STARTUP_LOG=str(metrics))
        t0 = time.perf_counter()
        process = subprocess.Popen([str(exe), "--allow-multi"], env=env, cwd=APP)
        try:
            assert wait_for(metrics.exists, 35)
            startup_ms = round((time.perf_counter() - t0) * 1000)
            details = json.loads(metrics.read_text())
            assert details["d2d_frames"] > 0
            window = native.wait_window(lambda t, w, h: t == "Windows AI助手-管理端", 10, process.pid)
            assert window
            hwnd = window[0]
            u = native._user32_typed()
            u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
            u.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
            u.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
            u.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0043)
            time.sleep(.3)
            r = wt.RECT(); p = wt.POINT()
            u.GetClientRect(hwnd, ctypes.byref(r)); u.ClientToScreen(hwnd, ctypes.byref(p))
            area = (p.x, p.y, p.x+r.right, p.y+r.bottom)
            reference = sample_pixels(ImageGrab.grab(bbox=area, all_screens=True))
            bright = [i for i, rgb in enumerate(reference) if min(rgb) > 150]
            # A locked or unavailable desktop may return all black. Never count it as app flicker.
            visual = len(bright) / len(reference) > .55
            if visual and label == "after":
                ImageGrab.grab(bbox=area, all_screens=True).save(ROOT / "build" / "native-restore-ready.png")
            rows = []
            for attempt in range(cycles):
                u.PostMessageW(hwnd, 0x0112, 0xF020, 0)
                assert native._wait_until(lambda: bool(u.IsIconic(hwnd)), 5, .01)
                time.sleep(.12)
                frames = []
                stop = threading.Event()
                start = time.perf_counter()

                def take_frames():
                    while not stop.is_set():
                        if u.IsIconic(hwnd):
                            time.sleep(.005); continue
                        image = ImageGrab.grab(bbox=area, all_screens=True)
                        pixels = sample_pixels(image)
                        if not u.IsIconic(hwnd):
                            black = sum(max(pixels[i]) < 25 for i in bright) / len(bright)
                            frames.append({"ms": round((time.perf_counter()-start)*1000), "black_fraction": round(black, 4)})
                            if black > .02 and len([f for f in frames if f["black_fraction"] > .02]) == 1:
                                image.save(ROOT / "build" / f"native-restore-{label}-black-{attempt+1}.png")
                        time.sleep(.005)

                thread = threading.Thread(target=take_frames) if visual else None
                if thread: thread.start()
                try:
                    u.PostMessageW(hwnd, 0x0112, 0xF120, 0)
                    assert native._wait_until(lambda: not u.IsIconic(hwnd) and u.IsWindowVisible(hwnd), 5, .005)
                    result = ctypes.c_size_t()
                    assert native.user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, 3000, ctypes.byref(result))
                    elapsed = round((time.perf_counter()-start)*1000)
                    time.sleep(.45)
                finally:
                    stop.set()
                    if thread: thread.join(timeout=5)
                row = {"restore_ms":elapsed, "frames":frames, "max_black_fraction":max((x["black_fraction"] for x in frames), default=None)}
                rows.append(row);print(label, attempt+1, elapsed, row["max_black_fraction"], flush=True)
            u.SetWindowPos(hwnd, ctypes.c_void_p(-2), 0, 0, 0, 0, 0x0003)
            result = {"visual_capture_available":visual, "startup_ms":startup_ms, "d2d_frames":details["d2d_frames"], "restores":rows, "median_restore_ms":statistics.median(x["restore_ms"] for x in rows), "memory":memory_sample(process.pid)}
            (ROOT / "build" / f"native-restore-{label}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print("visual capture",visual,"memory",result["memory"]["working_set_mib"], flush=True)
        finally:
            native.kill_tree(process)
            if staged_baseline:
                exe.unlink(missing_ok=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("label",choices=("before","after"))
    ap.add_argument("--cycles",type=int,default=5)
    args=ap.parse_args()
    run(args.label,max(1,args.cycles))
