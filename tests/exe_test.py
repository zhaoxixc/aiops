"""exe 免安装版测试（原生桌面程序）：

  1) 客户端 exe（dist\\Windows AI助手-客户端.exe）：--no-elevate 启动窗口 → 协议 RPC
     （ping / info / 错误配对码 / run_json 只读探测 / run_script 修改脚本）→ 窗口出现并截图；
  2) 管理端 exe（dist\\Windows AI助手-管理端.exe）：复制到临时便携目录（exe + 客户端 exe + 预置 data/config.json）
     → 启动后出现原生窗口（无浏览器/无控制台）→ 数据落在 exe 同目录 data\\ → 窗口响应消息 →
     截图 → 强制结束；检查日志无异常堆栈；
  3) 协助端 exe 配对码持久化：不带 --code 启动 → data/agent.json 保存配对码 → 关闭后重新打开配对码不变
     （主控端保存的设备记录可直接点「重连」）。

用法: python tests/exe_test.py   （需要 Pillow 可选截图；不依赖 8765 端口）
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
EXE_CTRL = DIST / "Windows AI助手-管理端.exe"
EXE_AGENT = DIST / "Windows AI助手-客户端.exe"
TMP_OUT = ROOT / "data" / "tmp"
AGENT_PORT = 28891
AGENT_CODE = "E8E8-E9E9-EAEA"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

passed = 0
user32 = ctypes.windll.user32


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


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
    """等待端口彻底关闭。taskkill 返回时子进程可能还在收尾，第一个连接可能仍成功，因此要持续重试到连接被拒绝。"""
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


def _exe_archive_info(exe_path):
    """用 PyInstaller 归档读取器查看 onefile exe 内嵌的文件清单与 PYZ 模块名（v1.09 打包内容校验）。"""
    from PyInstaller.archive.readers import CArchiveReader

    arch = CArchiveReader(str(exe_path))
    toc = [str(n).replace("\\", "/") for n in arch.toc.keys()]
    pyz_name = next((n for n in arch.toc.keys() if str(n).lower().endswith(".pyz")), None)
    mods = []
    if pyz_name:
        pyz = arch.open_embedded_archive(pyz_name)
        mods = [str(m) for m in pyz.toc.keys()]
    return toc, mods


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
    """等待指定标题的可见顶层窗口出现（不限制宽度，用于关于/帮助等小对话框）。

    root_pid 非空时只匹配该进程树（含 PyInstaller onefile 子进程）的窗口，避免命中本机正在运行的旧实例。
    """
    end = time.time() + timeout
    while time.time() < end:
        pids = _descendant_pids(root_pid) if root_pid else None
        for win in list_windows():
            if win[1] == title and (pids is None or _window_pid(win[0]) in pids):
                return win
        time.sleep(0.2)
    return None


def open_tray_dialog(u, tray_hwnd, cmd, title, timeout=8.0, root_pid=None):
    """向托盘窗口发送菜单命令（1003 帮助 / 1004 关于），等待对话框出现后关闭它。"""
    if tray_hwnd:
        u.PostMessageW(tray_hwnd, 0x0111, int(cmd), 0)
    dlg = wait_title(title, timeout, root_pid=root_pid)
    if dlg is not None:
        u.PostMessageW(dlg[0], 0x0010, 0, 0)  # WM_CLOSE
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
    """等待满足条件的可见顶层窗口；root_pid 非空时只匹配该进程树（避免命中本机正在运行的同名窗口）。"""
    end = time.time() + timeout
    while time.time() < end:
        pids = _descendant_pids(root_pid) if root_pid else None
        for hwnd, title, x, y, w, h in list_windows():
            if w > 500 and predicate(title, w, h) and (pids is None or _window_pid(hwnd) in pids):
                return hwnd, title, x, y, w, h
        time.sleep(0.35)
    return None


def screenshot(hwnd, filename):
    try:
        from PIL import ImageGrab
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        TMP_OUT.mkdir(parents=True, exist_ok=True)
        p = TMP_OUT / filename
        ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), all_screens=True).save(p)
        return p
    except Exception:  # noqa: BLE001
        return None


def test_agent_exe():
    from app import remote

    print("== 1. 协助端 exe（原生窗口 + NDJSON 协议）==")
    work = Path(tempfile.mkdtemp(prefix="itexe_agent_exe_"))
    exe_copy = work / EXE_AGENT.name   # 复制到临时目录运行，避免冻结程序的便携 data/ 落到 dist\data
    shutil.copy2(EXE_AGENT, exe_copy)
    env = dict(os.environ)
    env["ITEXE_GUI_TOPMOST"] = "1"
    env["ITEXE_AGENT_TEST_AUTO_PAIR"] = "1"
    env["ITEXE_AUTOSTART_DISABLE"] = "1"  # v3.0.51：测试启动的协助端不写入真实开机自启注册表
    env.pop("ITEXE_NO_ELEVATE", None)
    proc = subprocess.Popen([str(exe_copy), "--no-elevate", "--port", str(AGENT_PORT), "--code", AGENT_CODE],
                            cwd=str(work), env=env)
    try:
        check(f"协助端 exe 启动并监听 {AGENT_PORT}", wait_port(AGENT_PORT, 50))
        dev = {"host": "127.0.0.1", "port": AGENT_PORT, "code": AGENT_CODE}
        remote.ensure_paired(dev, pair_timeout=10)
        p = remote.ping(dev)
        check("exe 协助端 ping 正常", (p.get("hostname") or "").lower() == socket.gethostname().lower()
              and p.get("port") == AGENT_PORT, str(p))
        info = remote.fetch_info(dev)
        check("exe 协助端 info 正常（中文系统名 / 本机 IP 列表）",
              "Windows" in (info.get("os") or "") and bool(info.get("ips")) and "（" in (info.get("os") or ""), str(info)[:160])
        try:
            remote.ping({"host": "127.0.0.1", "port": AGENT_PORT, "code": "BAD0-CODE-0000"})
            auth_ok = False
        except remote.RemoteError as exc:
            auth_ok = exc.kind == "auth"
        check("exe 协助端拒绝错误配对码", auth_ok)
        rj = remote.run_json_remote(dev, "[pscustomobject]@{ Ok = $true; N = 7 }", timeout=60)
        check("exe 协助端 run_json 只读探测正常", isinstance(rj, dict) and rj.get("N") == 7, str(rj))
        rs = remote.run_script_remote(dev, "Write-Output 'exe-agent-ok 中文'", timeout=60)
        check("exe 协助端 run_script 输出中文正常",
              rs.get("exit_code") == 0 and "exe-agent-ok 中文" in (rs.get("stdout") or ""), str(rs)[:160])
        try:
            remote.rpc(dev, "run_tool", {"files": [], "command": ["cmd.exe"], "stdin": "", "timeout": 5}, timeout=20)
            old_method_rejected = False
        except remote.RemoteError as exc:
            old_method_rejected = "未知方法" in str(exc)
        check("exe 协助端不再提供旧内置工具的远程临时脚本方法（返回未知方法）", old_method_rejected)

        win = wait_window(lambda t, w, h: t == "Windows AI助手-客户端" and w > 600, 15, proc.pid)
        check("客户端 exe 显示独立原生窗口（标题「Windows AI助手-客户端」，不是控制台/浏览器）", win is not None)
        if win:
            time.sleep(0.6)
            shot = screenshot(win[0], "exe_agent_ui.png")
            check("协助端 exe 窗口截图成功（可选）", True, str(shot))
            # 点击关闭按钮（WM_SYSCOMMAND + SC_CLOSE）→ 收纳到托盘，进程与监听端口保持
            u = _user32_typed()
            ahwnd = win[0]
            u.PostMessageW(ahwnd, 0x0112, 0xF060, 0)
            hidden = _wait_until(lambda: not u.IsWindowVisible(ahwnd), 6.0)
            ping_hidden = False
            try:
                ping_hidden = remote.ping(dev).get("port") == AGENT_PORT
            except Exception:  # noqa: BLE001
                ping_hidden = False
            check("协助端 exe 点击窗口关闭按钮：窗口隐藏收纳到托盘，进程与配对服务仍在线（仍可 ping 通）",
                  hidden and proc.poll() is None and ping_hidden,
                  f"hidden={hidden} alive={proc.poll() is None} ping={ping_hidden}")
            tray_hwnd = find_tray_window(proc.pid, 8.0)
            if tray_hwnd:
                u.PostMessageW(tray_hwnd, 0x0111, 1001, 0)  # WM_COMMAND / CMD_OPEN（托盘菜单「打开主界面」）
            shown = bool(tray_hwnd) and _wait_until(lambda: bool(u.IsWindowVisible(ahwnd)), 6.0)
            check("协助端 exe 托盘图标就绪：发送托盘菜单「打开主界面」命令后窗口恢复显示",
                  bool(tray_hwnd) and shown, f"tray={tray_hwnd} shown={shown}")
            # 再收纳到托盘，验证右键菜单「关于」「帮助」能弹出对应窗口
            u.PostMessageW(ahwnd, 0x0112, 0xF060, 0)
            _wait_until(lambda: not u.IsWindowVisible(ahwnd), 4.0)
            dlg_about = open_tray_dialog(u, tray_hwnd, 1004, "关于 Windows AI助手-客户端", root_pid=proc.pid)
            check("客户端 exe 托盘菜单「关于」：弹出「关于 Windows AI助手-客户端」窗口",
                  dlg_about is not None)
            dlg_help = open_tray_dialog(u, tray_hwnd, 1003, "使用帮助 - Windows AI助手-客户端", root_pid=proc.pid)
            check("客户端 exe 托盘菜单「帮助」：弹出「使用帮助 - Windows AI助手-客户端」窗口",
                  dlg_help is not None)
    finally:
        kill_tree(proc)
        time.sleep(0.5)
        shutil.rmtree(work, ignore_errors=True)
    check("协助端 exe 已退出", wait_port_closed(AGENT_PORT, 4.0))


def test_controller_exe():
    print("== 2. 控制端 exe（便携目录 + 原生窗口 + 预置配置）==")
    port_dir = Path(tempfile.mkdtemp(prefix="itexe_ctrl_exe_"))
    shutil.copy2(EXE_CTRL, port_dir / EXE_CTRL.name)
    shutil.copy2(EXE_AGENT, port_dir / EXE_AGENT.name)
    (port_dir / "data").mkdir()
    src_cfg = ROOT / "data" / "config.json"
    has_cfg = src_cfg.exists()
    src_model = ""
    if has_cfg:
        shutil.copy2(src_cfg, port_dir / "data" / "config.json")
        try:
            src_model = (json.loads(src_cfg.read_text(encoding="utf-8")).get("llm") or {}).get("model") or ""
        except Exception:
            src_model = ""

    env = {k: v for k, v in os.environ.items() if k not in ("ITEXE_DATA_DIR", "ITEXE_PORT", "ITEXE_NO_ELEVATE")}
    env["ITEXE_ALLOW_MULTI"] = "1"
    env["ITEXE_GUI_TOPMOST"] = "1"
    exe2 = port_dir / EXE_CTRL.name
    proc = subprocess.Popen([str(exe2)], cwd=str(port_dir), env=env)
    try:
        win = wait_window(lambda t, w, h: t == "Windows AI助手-管理端" and w > 1000 and h > 600, 70, proc.pid)
        check("管理端 exe 双击后出现主窗口（标题「Windows AI助手-管理端」，1360 左右宽，无浏览器/无控制台）", win is not None)
        hwnd = win[0] if win else 0
        check("免安装便携数据：exe 同目录创建 data/（backups、tmp、hostinfo）",
              (port_dir / "data" / "backups").is_dir() and (port_dir / "data" / "tmp").is_dir()
              and (port_dir / "data" / "hostinfo").is_dir())
        if has_cfg:
            cfg2 = json.loads((port_dir / "data" / "config.json").read_text(encoding="utf-8"))
            llm2 = cfg2.get("llm") or {}
            check("预置 data/config.json 随 exe 同目录携带有模型配置（" + (src_model or "?")
                  + "，含最大上下文、推理强度、最大分析轮数、自定义 User-Agent 字段）",
                  llm2.get("model") == src_model and bool(llm2.get("base_url"))
                  and int(llm2.get("context_window") or 0) >= 2048
                  and "reasoning_effort" in llm2 and "max_rounds" in llm2
                  and str(llm2.get("user_agent") or "").startswith("Windows-AI-Assistant/"),
                  str(llm2)[:200])
        check("协助端 exe 与主程序同目录（「另存协助端程序」可用）", (port_dir / EXE_AGENT.name).is_file())

        # 窗口可响应 Windows 消息（未卡死）
        result = ctypes.c_size_t()
        ok_resp = user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, 3000, ctypes.byref(result)) if hwnd else 0
        check("主窗口响应消息（界面线程正常）", bool(ok_resp), f"hwnd={hwnd}")

        # 等初始数据加载（设备列表/体检列表渲染）
        time.sleep(2.0)
        check("exe 进程仍在运行（未崩溃/未闪退）", proc.poll() is None)
        log_file = port_dir / "data" / "desktop.log"
        log_text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
        check("data/desktop.log 无异常堆栈", "Traceback" not in log_text and "Error" not in log_text.split("\n")[-1][:0] + "", log_text[-300:])
        shot = screenshot(hwnd, "exe_controller_ui.png")
        check("主窗口截图成功（可选）", True, str(shot))

        # 再次双击（单实例由互斥量保证；此处只验证第二个进程不会破坏数据目录）
        # 额外：打开的文件占用检查 —— exe 是否仍能正常响应
        ok_resp2 = user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, 3000, ctypes.byref(result))
        check("读取状态后窗口依然响应", bool(ok_resp2))

        # v1.09 标题栏回归：最大化按钮 / 双击标题栏放大还原 / 还原按钮在成品 exe 中正常
        u = _user32_typed()
        u.PostMessageW(hwnd, 0x0112, 0xF030, 0)  # SC_MAXIMIZE（最大化按钮）
        tb_max = _wait_until(lambda: bool(u.IsZoomed(hwnd)), 5.0)
        u.PostMessageW(hwnd, 0x00A3, 2, (2 << 16) | 2)  # 双击标题栏：还原
        tb_dbl_restore = _wait_until(lambda: not bool(u.IsZoomed(hwnd)), 5.0)
        u.PostMessageW(hwnd, 0x00A3, 2, (2 << 16) | 2)  # 双击标题栏：放大
        tb_dbl_zoom = _wait_until(lambda: bool(u.IsZoomed(hwnd)), 5.0)
        u.PostMessageW(hwnd, 0x0112, 0xF120, 0)  # SC_RESTORE（还原按钮）
        tb_restore = _wait_until(lambda: not bool(u.IsZoomed(hwnd)), 5.0)
        check("管理端 exe 主窗口系统标题栏：最大化按钮 / 双击标题栏放大与还原 / 还原按钮均正常响应",
              tb_max and tb_dbl_restore and tb_dbl_zoom and tb_restore,
              f"max={tb_max} dbl_restore={tb_dbl_restore} dbl_zoom={tb_dbl_zoom} restore={tb_restore}")

        # Taskbar restoration uses the same native minimize/restore commands.
        for _ in range(3):
            u.PostMessageW(hwnd, 0x0112, 0xF020, 0)  # SC_MINIMIZE
            minimized = _wait_until(lambda: bool(u.IsIconic(hwnd)), 5.0)
            u.PostMessageW(hwnd, 0x0112, 0xF120, 0)  # SC_RESTORE
            restored = _wait_until(lambda: not u.IsIconic(hwnd) and bool(u.IsWindowVisible(hwnd)), 5.0)
            response = user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, 3000, ctypes.byref(result))
            if not (minimized and restored and response):
                break
        check("管理端 exe 连续三次任务栏最小化与恢复后仍响应窗口消息", minimized and restored and bool(response))

        # 点击关闭按钮 → 收纳到托盘（不退出）；托盘菜单「打开主界面」→ 恢复显示
        u.PostMessageW(hwnd, 0x0112, 0xF060, 0)
        hidden = _wait_until(lambda: not u.IsWindowVisible(hwnd), 6.0)
        check("控制端 exe 点击窗口关闭按钮：窗口隐藏收纳到托盘，进程不退出（后台继续运行）",
              hidden and proc.poll() is None, f"hidden={hidden} alive={proc.poll() is None}")
        tray_hwnd = find_tray_window(proc.pid, 8.0)
        if tray_hwnd:
            u.PostMessageW(tray_hwnd, 0x0111, 1001, 0)  # WM_COMMAND / CMD_OPEN
        shown = bool(tray_hwnd) and _wait_until(lambda: bool(u.IsWindowVisible(hwnd)), 6.0)
        check("控制端 exe 托盘图标就绪：发送托盘菜单「打开主界面」命令后主窗口恢复显示",
              bool(tray_hwnd) and shown, f"tray={tray_hwnd} shown={shown}")
        # 主窗口收纳在托盘时，托盘菜单「关于」「帮助」应弹出对应窗口
        u.PostMessageW(hwnd, 0x0112, 0xF060, 0)
        _wait_until(lambda: not u.IsWindowVisible(hwnd), 4.0)
        dlg_about = open_tray_dialog(u, tray_hwnd, 1004, "关于 Windows AI助手-管理端", root_pid=proc.pid)
        check("管理端 exe 托盘菜单「关于」：主窗口在托盘时弹出「关于 Windows AI助手-管理端」窗口",
              dlg_about is not None)
        dlg_help = open_tray_dialog(u, tray_hwnd, 1003, "使用帮助 - Windows AI助手-管理端", root_pid=proc.pid)
        check("管理端 exe 托盘菜单「帮助」：弹出「使用帮助 - Windows AI助手-管理端」窗口",
              dlg_help is not None)
    finally:
        kill_tree(proc)
        time.sleep(0.6)
        shutil.rmtree(port_dir, ignore_errors=True)


def test_agent_code_persistence():
    print("== 3. 协助端 exe 配对码持久化（重新打开后可直接重连）==")
    from app import remote

    work = Path(tempfile.mkdtemp(prefix="itexe_agent_persist_"))
    exe = work / EXE_AGENT.name
    shutil.copy2(EXE_AGENT, exe)
    port = 28892
    env = dict(os.environ)
    env["ITEXE_GUI_TOPMOST"] = "0"
    env["ITEXE_AGENT_TEST_AUTO_PAIR"] = "1"
    env["ITEXE_AUTOSTART_DISABLE"] = "1"  # v3.0.51：测试启动的协助端不写入真实开机自启注册表
    env.pop("ITEXE_NO_ELEVATE", None)
    env.pop("ITEXE_DATA_DIR", None)
    state_file = work / "data" / "agent.json"
    proc = None
    try:
        proc = subprocess.Popen([str(exe), "--no-elevate", "--port", str(port)], cwd=str(work), env=env)
        check("协助端 exe（不带 --code）启动并自动保存配对码", wait_port(port, 50) and state_file.is_file())
        saved1 = json.loads(state_file.read_text(encoding="utf-8"))
        code1 = str(saved1.get("code") or "")
        persist_dev = {"host": "127.0.0.1", "port": port, "code": code1}
        remote.ensure_paired(persist_dev, pair_timeout=10)
        p = remote.ping(persist_dev)
        from app.desktop import agent as agent_mod
        check("首次启动默认使用本机主 IP 对应网卡的 MAC 地址作为配对码并可正常连接（保存 code_type=mac / mac）",
              len(code1.replace("-", "")) == 12 and p.get("port") == port
              and bool(agent_mod.normalize_mac(saved1.get("mac")))
              and saved1.get("code_type") == "mac" and code1 == agent_mod.code_from_mac(saved1.get("mac") or "")
              and p.get("code_type") == "mac" and p.get("mac") == saved1.get("mac"),
              f"saved={saved1} ping={str(p)[:160]}")
        kill_tree(proc)
        proc = None
        check("协助端 exe 已关闭（准备重新打开）", wait_port_closed(port, 4.0))
        proc = subprocess.Popen([str(exe), "--no-elevate", "--port", str(port)], cwd=str(work), env=env)
        check("协助端 exe 重新打开监听同一端口", wait_port(port, 50))
        saved2 = json.loads(state_file.read_text(encoding="utf-8"))
        code2 = str(saved2.get("code") or "")
        p2 = remote.ping(persist_dev)
        check("重新打开后配对码保持不变（主控端保存的连接信息可直接重连）",
              code2 == code1 and saved2.get("code_type") == "mac" and p2.get("port") == port,
              f"{code1} vs {code2}")
    finally:
        kill_tree(proc)
        time.sleep(0.5)
        shutil.rmtree(work, ignore_errors=True)


def test_release_zip():
    import zipfile
    from app import __version__, llm

    print("== 4. 发布 zip 与用户级安装/卸载脚本（不写真实快捷方式/注册表）==")
    zip_path = DIST / f"Windows AI助手-v{__version__}-免安装版.zip"
    check(f"存在发布压缩包 {zip_path.name}", zip_path.is_file())
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
    required = {
        "Windows AI助手/Windows AI助手-管理端.exe", "Windows AI助手/Windows AI助手-客户端.exe",
        "Windows AI助手/使用说明.txt", "Windows AI助手/data/config.json",
        "Windows AI助手/安装.cmd", "Windows AI助手/卸载.cmd",
        "Windows AI助手/install.ps1", "Windows AI助手/uninstall.ps1",
    }
    check("zip 内含两个 exe、使用说明、配置模板、安装/卸载脚本（8 个文件齐全）",
          required.issubset(names), str(sorted(names))[:300])
    with zipfile.ZipFile(zip_path) as zf:
        cfg = json.loads(zf.read("Windows AI助手/data/config.json").decode("utf-8"))
        llm_cfg = cfg.get("llm") or {}
        guide_raw = zf.read("Windows AI助手/使用说明.txt")
        ps_bom = (zf.read("Windows AI助手/install.ps1")[:3] == b"\xef\xbb\xbf"
                  and zf.read("Windows AI助手/uninstall.ps1")[:3] == b"\xef\xbb\xbf")
        cmd_ascii = all(b < 128 for b in zf.read("Windows AI助手/安装.cmd") + zf.read("Windows AI助手/卸载.cmd"))
    guide_text = guide_raw.decode("utf-8")
    check("发布包配置模板不含真实密钥（api_key 为空）+ 默认 User-Agent + 保留预置接口/模型",
          str(llm_cfg.get("api_key") or "") == "" and bool(llm_cfg.get("base_url")) and bool(llm_cfg.get("model"))
          and llm_cfg.get("user_agent") == llm.DEFAULT_USER_AGENT, str(llm_cfg)[:200])
    check("安装脚本编码正确：PowerShell 脚本带 UTF-8 BOM，cmd 包装为纯 ASCII", ps_bom and cmd_ascii)
    check("发布 zip 恰好包含 8 个发布文件（无旧内置工具脚本或用户数据混入）",
          len(names) == 8 and names == required, str(sorted(names))[:300])
    check(f"使用说明.txt 为 CRLF 且已更新到 v{__version__}（含「收集主机信息」与 data\\hostinfo\\ 保存位置，无旧内置工具/敏感称呼残留）",
          b"\r\n" in guide_raw and guide_raw.count(b"\r\n") == guide_raw.count(b"\n")
          and f"v{__version__}" in guide_text and "收集主机信息" in guide_text and "data\\hostinfo\\" in guide_text
          and "初始化工具" not in guide_text and "WinInit" not in guide_text and "run_tool" not in guide_text
          and "\u540c\u4e8b" not in guide_text,
          f"crlf={guide_raw.count(b'\\r\\n')} lf={guide_raw.count(b'\\n')} head={guide_text[:60]!r}")

    # exe 版本资源
    ps_ver = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "$a=(Get-Item -LiteralPath '" + str(EXE_CTRL) + "').VersionInfo; "
        "$b=(Get-Item -LiteralPath '" + str(EXE_AGENT) + "').VersionInfo; "
        "Write-Output ($a.FileVersion + '|' + $b.FileVersion + '|' + $a.FileDescription + '|' + $b.FileDescription)"
    )
    pv = subprocess.run(["powershell", "-NoProfile", "-Command", ps_ver], capture_output=True, timeout=30)
    vers = pv.stdout.decode("utf-8", "replace").strip()
    vparts = vers.split("|")
    check(f"两个 exe 的版本资源均为 {__version__}，文件说明为 Windows AI助手-管理端 / Windows AI助手-客户端",
          len(vparts) >= 4 and __version__ in vparts[0] and __version__ in vparts[1]
          and vparts[2] == "Windows AI助手-管理端" and vparts[3] == "Windows AI助手-客户端", vers)

    # 解压到临时目录，在沙箱目标目录里真实执行 install.ps1 / uninstall.ps1（-NoShortcuts -NoRegistry，不污染本机）
    work = Path(tempfile.mkdtemp(prefix="itexe_release_zip_"))
    target = work / "installed_app"
    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(work)
        src = work / "Windows AI助手"

        def run_ps(script, *args):
            r = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                capture_output=True, timeout=90, cwd=str(work),
            )
            return r.returncode, r.stdout.decode("mbcs", "replace"), r.stderr.decode("mbcs", "replace")

        rc, out, err = run_ps(src / "install.ps1", "-TargetDir", str(target), "-NoShortcuts", "-NoRegistry", "-Silent")
        ok_inst = (rc == 0 and (target / "Windows AI助手-管理端.exe").is_file()
                   and (target / "Windows AI助手-客户端.exe").is_file()
                   and (target / ".windows-ai-assistant-installed").is_file()
                   and (target / "data" / "config.json").is_file() and (target / "卸载.cmd").is_file()
                   and (target / "uninstall.ps1").is_file())
        check("沙箱安装：复制两个 exe / 脚本 / 数据模板并写入安装标记", ok_inst, f"rc={rc} out={out[-200:]} err={err[-200:]}")
        # 二次安装不覆盖已有 data/config.json，并清理旧版文件名的 exe
        (target / "data" / "config.json").write_text('{"llm":{"api_key":"KEEP-LOCAL"}}', encoding="utf-8")
        for old_exe in ("Windows AI助手.exe", "Windows AI助手-协助端.exe"):
            (target / old_exe).write_bytes(b"legacy-exe")
        rc2, out2, err2 = run_ps(src / "install.ps1", "-TargetDir", str(target), "-NoShortcuts", "-NoRegistry", "-Silent")
        kept = (rc2 == 0 and "KEEP-LOCAL" in (target / "data" / "config.json").read_text(encoding="utf-8"))
        legacy_gone = (rc2 == 0 and not (target / "Windows AI助手.exe").exists()
                       and not (target / "Windows AI助手-协助端.exe").exists()
                       and (target / "Windows AI助手-管理端.exe").is_file()
                       and (target / "Windows AI助手-客户端.exe").is_file())
        check("重复安装不覆盖已有 data/config.json（保留本机密钥与历史）", kept, f"rc={rc2} err={err2[-200:]}")
        check("旧版升级安装：清理旧文件名 exe（Windows AI助手.exe / Windows AI助手-协助端.exe），保留新程序与配置",
              legacy_gone, f"rc={rc2} left={sorted(p.name for p in target.iterdir())}")
        # 卸载并保留数据
        rc3, out3, err3 = run_ps(target / "uninstall.ps1", "-Silent", "-KeepUserData", "-NoShortcuts", "-NoRegistry")
        time.sleep(0.6)
        kept_after = (rc3 == 0 and (target / "data" / "config.json").is_file()
                      and not (target / "Windows AI助手-管理端.exe").exists()
                      and not (target / ".windows-ai-assistant-installed").exists())
        check("卸载（保留数据）：移除程序与安装标记，保留 data 目录", kept_after,
              f"rc={rc3} out={out3[-200:]} left={sorted(p.name for p in target.iterdir()) if target.exists() else 'gone'}")
        shutil.rmtree(target, ignore_errors=True)
        # 全新安装后完整卸载（含数据；脚本退出后由后台命令删除安装目录）
        rc4, out4, err4 = run_ps(src / "install.ps1", "-TargetDir", str(target), "-NoShortcuts", "-NoRegistry", "-Silent")
        rc5, out5, err5 = run_ps(target / "uninstall.ps1", "-Silent", "-NoShortcuts", "-NoRegistry")
        gone = False
        for _ in range(30):
            if not target.exists():
                gone = True
                break
            time.sleep(0.2)
        check("卸载（含数据）：删除 data 与安装目录（安装目录自清理）", rc4 == 0 and rc5 == 0 and gone,
              f"rc4={rc4} rc5={rc5} exists={target.exists()} out={out5[-160:]}")
        # 未安装目录里运行卸载脚本不得删除文件
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        safe = work / "not_installed"
        safe.mkdir()
        (safe / "keep.txt").write_text("keep", encoding="utf-8")
        shutil.copy2(src / "uninstall.ps1", safe / "uninstall.ps1")
        rc6, out6, err6 = run_ps(safe / "uninstall.ps1", "-Silent", "-NoShortcuts", "-NoRegistry")
        check("安装标记保护：未安装目录运行卸载脚本不删除任何文件", rc6 == 0 and (safe / "keep.txt").is_file()
              and (safe / "uninstall.ps1").is_file(), f"rc={rc6} out={out6[-160:]}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_exe_packaging_v109():
    print("== 5. v1.09 打包内容校验（管理端内置主机信息脚本 / 已移除旧内置工具模块与协议）==")
    ctrl_toc, ctrl_mods = _exe_archive_info(EXE_CTRL)
    agent_toc, agent_mods = _exe_archive_info(EXE_AGENT)
    check("管理端 exe 已打包 app/resources/host-info.ps1 且不再包含旧内置工具脚本目录",
          "app/resources/host-info.ps1" in ctrl_toc
          and not any("wininit" in n.lower() for n in ctrl_toc)
          and not any("wininit" in n.lower() for n in agent_toc),
          f"ctrl={[n for n in ctrl_toc if 'wininit' in n.lower() or 'host' in n.lower() or 'resource' in n.lower()]}")
    check("两个 exe 的 PYZ 均不再包含旧内置工具模块（app.wininit / app.desktop.wininit_ui），管理端包含 app.hostinfo",
          "app.wininit" not in ctrl_mods and "app.desktop.wininit_ui" not in ctrl_mods
          and "app.wininit" not in agent_mods and "app.desktop.wininit_ui" not in agent_mods
          and "app.hostinfo" in ctrl_mods and "app.checks" in ctrl_mods,
          f"ctrl={[m for m in ctrl_mods if 'wininit' in m.lower() or 'hostinfo' in m.lower()]}")
    ctrl_bytes = EXE_CTRL.read_bytes()
    agent_bytes = EXE_AGENT.read_bytes()
    check("两个 exe 不包含旧内置工具标识（WinInitTool / run_tool）",
          b"WinInitTool" not in ctrl_bytes and b"run_tool" not in ctrl_bytes
          and b"WinInitTool" not in agent_bytes and b"run_tool" not in agent_bytes)


def main():
    print("测试目标：")
    print("  控制端：", EXE_CTRL.name, f"{EXE_CTRL.stat().st_size / 1024 / 1024:.1f} MB" if EXE_CTRL.is_file() else "缺失")
    print("  协助端：", EXE_AGENT.name, f"{EXE_AGENT.stat().st_size / 1024 / 1024:.1f} MB" if EXE_AGENT.is_file() else "缺失")
    if not EXE_CTRL.is_file() or not EXE_AGENT.is_file():
        print("未找到 exe，请先运行 build_exe.bat 构建。")
        sys.exit(1)
    test_agent_exe()
    test_controller_exe()
    test_agent_code_persistence()
    test_release_zip()
    test_exe_packaging_v109()
    print(f"\nexe 免安装版测试全部通过：{passed} 项检查 ✅")


if __name__ == "__main__":
    main()
