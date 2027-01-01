"""Windows AI助手 - 应用包。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_FALLBACK_VERSION = "27.1.1"


def _read_version() -> str:
    """版本号唯一来源：仓库根目录 version.json（打包后随资源一同分发）。"""
    candidates = []
    try:
        candidates.append(Path(__file__).resolve().parent.parent / "version.json")
    except Exception:  # noqa: BLE001
        pass
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(Path(meipass) / "version.json")
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            value = str((data or {}).get("app") or "").strip()
            if value:
                return value
        except Exception:  # noqa: BLE001
            continue
    return _FALLBACK_VERSION


__version__ = _read_version()
# 请求模型接口时默认发送的 User-Agent（可在「模型设置」自定义；留空则恢复此默认值）
DEFAULT_USER_AGENT = f"Windows-AI-Assistant/{__version__}"
