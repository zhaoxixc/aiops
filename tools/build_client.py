"""Build the standalone remote-assistance client exe with PyInstaller."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from build_common import ROOT, BUILD, DIST, CLIENT
import version_sync


def build_client() -> Path:
    icon = BUILD / "app.ico"
    if not icon.is_file():
        raise SystemExit("缺少 build/app.ico，请先运行 python tools/make_icon.py")
    version_sync.write_pyinstaller_version_files()
    version_sync.sync_config_template()
    work = BUILD / "pyinstaller-client"
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "Windows AI助手-客户端",
        "--icon", str(icon),
        "--version-file", str(BUILD / "version_agent.txt"),
        "--add-data", f"{icon};build",
        "--add-data", f"{ROOT / 'app' / 'design_tokens.json'};app",
        "--add-data", f"{ROOT / 'version.json'};.",
        "--workpath", str(work / "work"),
        "--specpath", str(work / "spec"),
        "--distpath", str(DIST),
        str(ROOT / "desktop_agent.py"),
    ]
    subprocess.run(args, cwd=ROOT, check=True)
    exe = DIST / CLIENT
    if not exe.is_file():
        raise SystemExit(f"客户端 exe 构建失败：{exe}")
    return exe


def main() -> int:
    exe = build_client()
    print(f"客户端 exe 已生成：{exe}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
