"""Compare real startup/restore and a synthetic long response with the legacy Tk controller."""
from __future__ import annotations

import ctypes
import json
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
import exe_test as native
from webview2_test import APP, HOST, ROOT, attach, free_port, start_host, wait_for


def working_set_mib(pid):
    from ctypes import wintypes as wt
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD)] + [(name, ctypes.c_size_t) for name in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]; kernel.OpenProcess.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    get_memory = ctypes.WinDLL("psapi").GetProcessMemoryInfo
    get_memory.argtypes = [wt.HANDLE, ctypes.POINTER(Counters), wt.DWORD]; get_memory.restype = wt.BOOL
    total = 0
    for child in native._descendant_pids(pid):
        handle = kernel.OpenProcess(0x0400 | 0x0010, False, child)
        if handle:
            try:
                counters = Counters(); counters.cb = ctypes.sizeof(counters)
                if get_memory(handle, ctypes.byref(counters), counters.cb): total += counters.WorkingSetSize
            finally: kernel.CloseHandle(handle)
    return round(total / 1048576, 1)


def restore_time(hwnd):
    u = native._user32_typed()
    u.PostMessageW(hwnd, 0x0112, 0xF020, 0)
    assert native._wait_until(lambda: bool(u.IsIconic(hwnd)), 5)
    begin = time.perf_counter()
    u.PostMessageW(hwnd, 0x0112, 0xF120, 0)
    end = time.monotonic() + 5
    while (u.IsIconic(hwnd) or not u.IsWindowVisible(hwnd)) and time.monotonic() < end:
        time.sleep(.005)
    assert not u.IsIconic(hwnd) and u.IsWindowVisible(hwnd)
    result = ctypes.c_size_t()
    assert native.user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, 3000, ctypes.byref(result))
    return round((time.perf_counter() - begin) * 1000)


def startup_samples(work):
    result = {"Tkinter-single": [], "WebView2-installed": []}
    for label in result:
        folder = work / label; folder.mkdir()
        for i in range(3):
            env = os.environ.copy(); env.update(ITEXE_ALLOW_MULTI="1", ITEXE_DATA_DIR=str(folder))
            metrics = folder / "startup.json"; metrics.unlink(missing_ok=True)
            if label.startswith("WebView2"):
                env["ITEXE_STARTUP_LOG"] = str(metrics)
                exe = HOST
            else:
                exe = ROOT / "dist/Windows AI助手-管理端.exe"
            begin = time.perf_counter(); p = subprocess.Popen([str(exe), "--allow-multi"], env=env, cwd=exe.parent)
            try:
                if label.startswith("WebView2"):
                    assert wait_for(metrics.exists, 35)
                    phases = json.loads(metrics.read_text())
                else:
                    assert native.find_tray_window(p.pid, 35)
                    phases = {}
                ready_ms = round((time.perf_counter() - begin) * 1000)
                win = native.wait_window(lambda title, w, h: title == "Windows AI助手-管理端", 10, p.pid)
                assert win
                time.sleep(0.5)
                row = {"ready_ms": ready_ms, "restore_ms": restore_time(win[0]), "working_set_mib": working_set_mib(p.pid), **phases}
                result[label].append(row)
                print(label, i + 1, row)
            finally:
                native.kill_tree(p)
                time.sleep(0.5)
    return result


def long_response_samples(work):
    markdown = "\n\n".join(f"## 检查结果 {i}\n**设备状态：** 正常，检查信息已记录。\n\n| 检查项 | 结果 |\n| --- | --- |\n| 驱动 | 正常 |\n| 网络 | 正常 |\n\n```powershell\nGet-Date\n```" for i in range(1, 81))
    chunks = [{"type": "assistant_delta", "text": markdown[i:i+16]} for i in range(0, len(markdown), 16)]
    events = chunks + [{"type": "final", "content": markdown}, {"type": "done"}]
    data = work / "render-tk"; data.mkdir()
    os.environ["ITEXE_DATA_DIR"] = str(data)
    from app.desktop import controller as tk_controller, theme
    root = tk_controller.tk.Tk(); root.withdraw(); root.attributes("-alpha", 0.0)
    try:
        with patch.object(tk_controller.ControllerApp, "_init_tray"), patch.object(tk_controller.ControllerApp, "_init_load"), patch.object(tk_controller.ControllerApp, "_schedule_polls"), patch.object(tk_controller.agent, "iter_agent_events", return_value=iter(events)):
            app = tk_controller.ControllerApp(root)
            app.config = {"llm": {"base_url": "http://mock.local", "model": "benchmark"}}
            app.status = {"base_url_configured": True}
            root.update(); app.set_input_text("长回答渲染测试")
            start = time.perf_counter(); app.send_chat()
            while app.busy and time.perf_counter() - start < 30:
                root.update(); time.sleep(.002)
            assert not app.busy and app._last_shell["got_final"]
            root.update_idletasks()
            tk_ms = round((time.perf_counter() - start) * 1000)
    finally:
        theme.cancel_window_timers(root); root.destroy()
    folder = work / "render-web"; folder.mkdir()
    (folder / "config.json").write_text('{"llm":{"base_url":"http://mock.local","model":"benchmark"}}', encoding="utf-8")
    debug = free_port(); metrics = folder / "startup.json"
    host = start_host(folder, debug, metrics)
    try:
        with sync_playwright() as pw:
            b = attach(pw, debug); assert wait_for(metrics.exists, 35)
            page = b.contexts[0].pages[0]
            body = "".join("event: " + ev["type"] + "\ndata: " + json.dumps(ev, ensure_ascii=False) + "\n\n" for ev in events)
            page.route("**/api/chat", lambda route: route.fulfill(status=200, content_type="text/event-stream", body=body))
            page.locator("#input").fill("长回答渲染测试")
            start = time.perf_counter(); page.locator("#btnSend").click()
            expect(page.locator(".msg.assistant .md h2")).to_have_count(80, timeout=30000)
            expect(page.locator("#btnSend")).to_be_enabled()
            web_ms = round((time.perf_counter() - start) * 1000)
            page.evaluate("window.chrome.webview.postMessage({type:'exit'})")
            host.wait(timeout=10)
    finally: native.kill_tree(host)
    return {"characters": len(markdown), "chunks": len(chunks), "tkinter_ms": tk_ms, "webview2_ms": web_ms}


def main():
    with tempfile.TemporaryDirectory(prefix="itexe_benchmark_", ignore_cleanup_errors=True) as d:
        work = Path(d)
        samples = startup_samples(work)
        result = {"startup": samples, "medians": {label: {key: statistics.median(row[key] for row in rows) for key in ("ready_ms", "restore_ms", "working_set_mib")} for label, rows in samples.items()},
                  "long_response": long_response_samples(work)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        (ROOT / "build/webview2-benchmark.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
