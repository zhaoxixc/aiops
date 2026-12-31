"""客户端开机自启：HKCU Run 注册表项 + agent.json 开关（默认启用）。

- 默认启用（agent.json 中没有 autostart 字段或非法值都按 True 处理）；
- 启用时写入 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run 的「Windows AI助手-客户端」值，
  值为当前客户端 exe（源码方式为 python + desktop_agent.py）加 --autostart 参数；
- 关闭时删除该注册表值，并在 agent.json 中记录 autostart=false；
- 测试可通过环境变量 ITEXE_AUTOSTART_DISABLE=1 跳过启动时的真实注册表同步，
  通过 ITEXE_AUTOSTART_REG_KEY 把读写重定向到临时注册表子键，避免污染真实启动项。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from ..util import DATA_DIR, load_json, save_json

RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Windows AI助手-客户端"
AUTOSTART_ARG = "--autostart"
STATE_PATH = DATA_DIR / "agent.json"


def supported() -> bool:
    """仅 Windows 支持注册表开机自启。"""
    return sys.platform == "win32"


def skipped() -> bool:
    """测试 / 调试开关：设置 ITEXE_AUTOSTART_DISABLE=1 时启动不同步真实注册表。"""
    return str(os.environ.get("ITEXE_AUTOSTART_DISABLE") or "").strip().lower() in ("1", "true", "yes", "on")


def _state_path(state_path: Path | None = None) -> Path:
    return Path(state_path) if state_path is not None else STATE_PATH


def _raw_state(state_path: Path | None = None) -> dict:
    data = load_json(_state_path(state_path), {})
    return dict(data) if isinstance(data, dict) else {}


def enabled(state_path: Path | None = None) -> bool:
    """是否开启开机自启；未设置或非法时默认开启（True）。"""
    raw = _raw_state(state_path)
    if "autostart" not in raw or raw.get("autostart") is None:
        return True
    value = raw.get("autostart")
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(value)


def save_flag(value: bool, state_path: Path | None = None) -> None:
    """把开机自启开关写入 agent.json（保留 code / code_type / mac 等其它字段）。"""
    path = _state_path(state_path)
    raw = _raw_state(path)
    raw["autostart"] = bool(value)
    save_json(path, raw)


def command() -> str:
    """登录启动命令：打包版直接运行客户端 exe；源码方式运行 desktop_agent.py；均带 --autostart。"""
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([sys.executable, AUTOSTART_ARG])
    script = Path(sys.argv[0]).resolve()
    return subprocess.list2cmdline([sys.executable, str(script), AUTOSTART_ARG])


def registry_key() -> str:
    override = str(os.environ.get("ITEXE_AUTOSTART_REG_KEY") or "").strip()
    return override or RUN_SUBKEY


def read_registry() -> str:
    """读取当前用户启动项中的客户端命令行；不存在或失败返回空字符串。"""
    if not supported():
        return ""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_key(), 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, VALUE_NAME)
            return str(value or "")
    except OSError:
        return ""


def write_registry(cmd: str | None = None) -> None:
    """写入 / 更新 HKCU Run 下的客户端开机自启项。"""
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, registry_key(), 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, str(cmd or command()))


def delete_registry() -> None:
    """删除 HKCU Run 下的客户端开机自启项（不存在时忽略）。"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_key(), 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except FileNotFoundError:
        pass
    except OSError as exc:
        if getattr(exc, "winerror", None) != 2:
            raise


def apply(value: bool) -> tuple[bool, str]:
    """应用开机自启开关：写入 / 删除 HKCU Run 并持久化到 agent.json；返回 (是否成功, 提示文案)。"""
    value = bool(value)
    if not supported():
        try:
            save_flag(value)
        except Exception as exc:  # noqa: BLE001
            return False, f"保存开机自启设置失败：{exc}"
        return True, ("已开启开机自启" if value else "已关闭开机自启")
    try:
        if value:
            write_registry()
        else:
            delete_registry()
    except Exception as exc:  # noqa: BLE001
        return False, f"{'开启' if value else '关闭'}开机自启失败：{exc}"
    try:
        save_flag(value)
    except Exception as exc:  # noqa: BLE001
        return False, f"保存开机自启设置失败：{exc}"
    return True, ("已开启开机自启：登录 Windows 后自动在后台启动" if value
                  else "已关闭开机自启：登录 Windows 后不再自动启动")


def sync_on_startup(state_path: Path | None = None) -> str:
    """客户端启动时校正开机自启注册表：默认启用时写入 / 更新启动项，已关闭时清理残留项。"""
    if not supported() or skipped():
        return ""
    try:
        if enabled(state_path):
            cmd = command()
            if read_registry() != cmd:
                write_registry(cmd)
            return "enabled"
        if read_registry():
            delete_registry()
        return "disabled"
    except Exception:  # noqa: BLE001
        return ""
