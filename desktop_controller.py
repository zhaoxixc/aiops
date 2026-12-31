#!/usr/bin/env python3
"""Windows AI助手（控制端 / 主控端）桌面版入口 —— 原生窗口应用，无需浏览器。

用法:
    python desktop_controller.py
"""
from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.desktop.controller import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
