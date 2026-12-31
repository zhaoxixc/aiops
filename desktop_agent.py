#!/usr/bin/env python3
"""Windows AI助手-客户端（协助端 / 被控端）桌面版入口。

用法:
    python desktop_agent.py                 # 启动协助端窗口（默认端口 28765，非管理员时弹出 UAC）
    python desktop_agent.py --no-elevate    # 不提权（调试/测试）
    python desktop_agent.py --port 28800 --code XXXX-XXXX-XXXX
"""
from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.desktop.agent import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
