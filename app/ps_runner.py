"""PowerShell 执行器：统一处理 UTF-8 编码、超时、JSON 解析与按需提权。

设计要点：
- 所有脚本写入 UTF-8(BOM) 临时 .ps1 文件由 Windows PowerShell 5.1 执行；
- 输出通过文件（.NET UTF8 写入）回传，彻底绕开控制台编码乱码问题；
- elevate=True 且当前非管理员时，经 UAC 弹窗启动子进程执行，结果仍回传文件。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path

from .util import temp_file

PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
CREATE_NO_WINDOW = 0x08000000
_native_local_worker = threading.Semaphore(1)

PRELUDE = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
$InformationPreference = 'SilentlyContinue'
$VerbosePreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
""".strip()


def _is_admin_impl() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


_ADMIN = None


def is_admin() -> bool:
    global _ADMIN
    if _ADMIN is None:
        _ADMIN = _is_admin_impl()
    return _ADMIN


# ---------------------------------------------------------------- 远程设备上下文
# 同一进程既服务本机探测也可代理远程探测：当前线程设置了 active device 时，
# run_json / run_script 会通过 TCP 转发到对方电脑上的「远程协助端」执行。
_ctx = threading.local()


def set_active_device(device: dict | None) -> None:
    """设置当前线程的远程目标设备；None 表示本机。"""
    _ctx.device = device or None


def get_active_device() -> dict | None:
    return getattr(_ctx, "device", None)


def set_cancel_event(cancel_check) -> None:
    """设置当前线程的取消检查回调（返回 True 表示取消正在执行的命令）。"""
    _ctx.cancel_check = cancel_check or None


def get_cancel_event():
    return getattr(_ctx, "cancel_check", None)


def is_cancelled() -> bool:
    cb = get_cancel_event()
    if not cb:
        return False
    try:
        return bool(cb())
    except Exception:  # noqa: BLE001
        return False


def ps_lit(s: str) -> str:
    """把 Python 字符串转成 PowerShell 单引号字面量。"""
    return "'" + str(s).replace("'", "''") + "'"


def _write_ps1(path: Path, text: str) -> None:
    # UTF-8 带 BOM，确保 Windows PowerShell 5.1 正确识别中文
    path.write_text(text, encoding="utf-8-sig")


def _kill_tree(pid: int) -> None:
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        pass


def _run_ps_file(ps1_path: Path, timeout: int, cancel_check=None):
    """直接运行一个 .ps1 文件，返回 (exit_code, stdout, stderr, timed_out, cancelled)。"""
    if os.environ.get("ITEXE_NATIVE_MODE") == "1":
        # Bound local PowerShell workers so simultaneous checks cannot multiply their RAM use.
        with _native_local_worker:
            return _run_ps_process(ps1_path, timeout, CREATE_NO_WINDOW, cancel_check)
    return _run_ps_process(ps1_path, timeout, CREATE_NO_WINDOW, cancel_check)


def _run_ps_process(ps1_path: Path, timeout: int, creationflags: int, cancel_check=None):
    proc = subprocess.Popen(
        [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(ps1_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    deadline = time.monotonic() + max(1, int(timeout))
    try:
        while True:
            if cancel_check and cancel_check():
                _kill_tree(proc.pid)
                try:
                    out, err = proc.communicate(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    out, err = b"", b""
                return (-3, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), False, True)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(proc.args, timeout)
            try:
                out, err = proc.communicate(timeout=min(0.25, remaining))
                return (proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), False, False)
            except subprocess.TimeoutExpired:
                continue
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        try:
            out, err = proc.communicate(timeout=5)
        except Exception:
            out, err = b"", b""
        return (-1, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), True, False)


def _run_captured(body: str, timeout: int = 90, elevate: bool = False, cancel_check=None) -> dict:
    """在 PowerShell 中执行 body，结果写入临时文件后读取。

    返回 dict(exit_code, stdout, stderr, timed_out, elevated, cancelled)。
    """
    out_file = temp_file(".out.txt")
    exit_file = temp_file(".exit.txt")
    script_file = temp_file(".ps1")
    out_file.unlink(missing_ok=True)
    exit_file.unlink(missing_ok=True)
    if cancel_check is None:
        cancel_check = get_cancel_event()

    inner = "\n".join([
        "$__itexe_code = 0",
        "$__itexe_out = ''",
        "try {",
        "    $__itexe_out = & {",
        body,
        "    } 2>&1 | Out-String -Width 300",
        "    if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { $__itexe_code = [int]$LASTEXITCODE }",
        "} catch {",
        "    $__itexe_out = [string]$__itexe_out + \"`n\" + ($_ | Out-String)",
        "    $__itexe_code = 1",
        "}",
        "try { [IO.File]::WriteAllText(" + ps_lit(out_file) + ", [string]$__itexe_out, (New-Object System.Text.UTF8Encoding($false))) } catch {}",
        "try { [IO.File]::WriteAllText(" + ps_lit(exit_file) + ", [string]$__itexe_code, (New-Object System.Text.UTF8Encoding($false))) } catch {}",
    ])
    _write_ps1(script_file, PRELUDE + "\n" + inner)

    try:
        # ITEXE_NO_ELEVATE=1 用于自动化测试：跳过 UAC 提权，直接以当前权限执行
        need_elevate = elevate and not is_admin() and os.environ.get("ITEXE_NO_ELEVATE") != "1"
        if need_elevate:
            outer_file = temp_file(".ps1")
            outer = "\n".join([
                "try {",
                "    $p = Start-Process -FilePath " + ps_lit(PS) + " -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList @("
                + ", ".join(ps_lit(a) for a in ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script_file)])
                + ")",
                "    exit $p.ExitCode",
                "} catch {",
                "    [Console]::Error.WriteLine($_.Exception.Message)",
                "    exit 99",
                "}",
            ])
            _write_ps1(outer_file, outer)
            try:
                code, out, err, timed_out, cancelled = _run_ps_file(outer_file, timeout, cancel_check)
            finally:
                outer_file.unlink(missing_ok=True)
            if code == 99 and not cancelled:
                return {
                    "exit_code": -2, "stdout": "", "timed_out": False, "elevated": False, "cancelled": False,
                    "stderr": "未获得管理员授权（UAC 已取消或失败）" + (("：" + err.strip()) if err.strip() else ""),
                }
        else:
            code, out, err, timed_out, cancelled = _run_ps_file(script_file, timeout, cancel_check)

        # 脚本内部 catch 会把错误并入 out；这里读回 UTF-8 结果文件
        if out_file.exists():
            out = out_file.read_text(encoding="utf-8", errors="replace")
        exit_code = code
        if not cancelled and exit_file.exists():
            try:
                exit_code = int(exit_file.read_text(encoding="utf-8").strip() or "0")
            except Exception:
                pass
        if timed_out:
            exit_code = -1
            out = (out or "") + f"\n[超时] 命令执行超过 {timeout} 秒，已终止。"
        if cancelled:
            exit_code = -3
            out = (out or "") + "\n[已取消] 用户已取消执行，命令进程已终止。"
        return {
            "exit_code": exit_code, "stdout": out or "", "stderr": err or "",
            "timed_out": timed_out, "elevated": bool(need_elevate), "cancelled": bool(cancelled),
        }
    finally:
        for f in (out_file, exit_file, script_file):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass


def run_script(body: str, timeout: int = 90, elevate: bool = False) -> dict:
    """执行一段 PowerShell 脚本（无需返回 JSON），返回执行结果 dict。

    若当前线程设置了远程设备上下文，则在对方电脑的协助端上执行。
    """
    if is_cancelled():
        return {"exit_code": -3, "stdout": "", "stderr": "操作已取消", "timed_out": False,
                "elevated": False, "cancelled": True}
    device = get_active_device()
    if device:
        from . import remote
        try:
            return remote.run_script_remote(device, body, timeout=timeout, elevate=elevate,
                                            cancel_check=get_cancel_event())
        except remote.RemoteError as exc:
            cancelled = exc.kind == "cancelled"
            return {"exit_code": -3 if cancelled else -1, "stdout": "", "stderr": str(exc),
                    "timed_out": exc.kind == "timeout", "elevated": False, "cancelled": cancelled}
        except Exception as exc:  # noqa: BLE001
            return {"exit_code": -1, "stdout": "", "stderr": f"远程执行异常：{exc}",
                    "timed_out": False, "elevated": False, "cancelled": False}
    return _run_captured(body, timeout=timeout, elevate=elevate, cancel_check=get_cancel_event())


def run_json(body: str, timeout: int = 90, elevate: bool = False):
    """执行 PowerShell 探测脚本，脚本返回值经 ConvertTo-Json 回传为 Python 对象。

    如果脚本抛异常，返回 {"__error": "..."}。
    若当前线程设置了远程设备上下文，则在对方电脑的协助端上执行。
    """
    if is_cancelled():
        return {"__error": "操作已取消", "__cancelled": True}
    device = get_active_device()
    if device:
        from . import remote
        try:
            return remote.run_json_remote(device, body, timeout=timeout, cancel_check=get_cancel_event())
        except remote.RemoteError as exc:
            if exc.kind == "cancelled":
                return {"__error": "操作已取消", "__cancelled": True}
            return {"__error": f"远程执行失败：{exc}"}
        except Exception as exc:  # noqa: BLE001
            return {"__error": f"远程执行异常：{exc}"}
    json_file = temp_file(".json")
    json_file.unlink(missing_ok=True)
    wrapper = "\n".join([
        "$__itexe_result = $null; $__itexe_err = ''",
        "try { $__itexe_result = & {",
        body,
        "} } catch { $__itexe_err = ($_ | Out-String).Trim() }",
        "if ($__itexe_err) {",
        "    $__itexe_payload = ConvertTo-Json -InputObject @{ __error = $__itexe_err } -Depth 4 -Compress",
        "} else {",
        "    if ($null -eq $__itexe_result) { $__itexe_result = @() }",
        "    $__itexe_payload = ConvertTo-Json -InputObject $__itexe_result -Depth 9 -Compress",
        "}",
        "try { [IO.File]::WriteAllText(" + ps_lit(json_file) + ", [string]$__itexe_payload, (New-Object System.Text.UTF8Encoding($false))) } catch {}",
    ])
    if elevate and not is_admin():
        # 提权场景：_run_captured 负责外层提权，这里直接用 run_script 不行（需要我们的包装逻辑），
        # 简单复用：把 wrapper 包进一个输出 JSON 到 json_file 的脚本，仍走 _run_captured。
        pass
    res = _run_captured(wrapper, timeout=timeout, elevate=elevate, cancel_check=get_cancel_event())
    if res.get("cancelled"):
        try:
            json_file.unlink(missing_ok=True)
        except Exception:
            pass
        return {"__error": "操作已取消", "__cancelled": True}
    try:
        text = json_file.read_text(encoding="utf-8", errors="replace").strip()
    except Exception:
        text = ""
    finally:
        try:
            json_file.unlink(missing_ok=True)
        except Exception:
            pass
    if not text:
        return {"__error": (res.get("stderr") or res.get("stdout") or "PowerShell 未返回任何结果").strip()[:1000]}
    try:
        return json.loads(text)
    except Exception as exc:
        return {"__error": f"解析 PowerShell 输出失败: {exc}; 原始输出: {text[:300]}"}
