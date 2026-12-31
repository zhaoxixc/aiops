"""Build a directory-mode portable release with the existing standalone client for sharing."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from pack_release import BUILD, DIST, ROOT, read_version

FAST = DIST / "快速启动版"
WORK = BUILD / "fast"
CONTROLLER = "Windows AI助手-管理端"
CLIENT = "Windows AI助手-客户端"
INSTRUCTIONS = """Windows AI助手 · 快速启动版

请完整解压此压缩包。双击管理端或客户端文件夹中的同名 exe 即可运行。
首次使用请在管理端模型设置中填写接口信息。配置和排查记录保存在本级 data 目录。
不要单独移动文件夹中的 exe，程序运行需要同目录的 _internal 文件夹。
如需把客户端发给其他电脑，可直接发送本级独立的「Windows AI助手-客户端.exe」，
也可以在管理端点击「另存客户端程序…」导出该独立文件。
升级时保留原有 data 目录和 .itexe-fast 文件。
"""


def main() -> int:
    standalone = DIST / f"{CLIENT}.exe"
    if not standalone.is_file():
        raise SystemExit("请先构建单文件版客户端（build_exe.bat）")
    template = json.loads((BUILD / "config_template.json").read_text(encoding="utf-8"))
    if str(template.get("llm", {}).get("api_key") or "").strip():
        raise SystemExit("发布配置模板不能包含 API Key")
    WORK.mkdir(parents=True, exist_ok=True)
    FAST.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.setdefault("PYINSTALLER_CONFIG_DIR", str(BUILD / "pyinstaller-cache"))
    for name, entry, version_file, resources in (
        (CONTROLLER, "desktop_controller.py", "version_controller.txt", ["remote_agent;remote_agent", "app/resources;app/resources", "app/design_tokens.json;app", "version.json;."]),
        (CLIENT, "desktop_agent.py", "version_agent.txt", ["app/design_tokens.json;app", "version.json;."]),
    ):
        args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
                "--name", name, "--icon", str(BUILD / "app.ico"), "--version-file", str(BUILD / version_file),
                "--distpath", str(FAST), "--workpath", str(WORK), "--specpath", str(WORK),
                "--add-data", f"{BUILD / 'app.ico'};build"]
        for resource in resources:
            src, dest = resource.split(";", 1)
            args.extend(["--add-data", f"{ROOT / src};{dest}"])
        subprocess.run([*args, str(ROOT / entry)], cwd=ROOT, env=env, check=True)
    shutil.copy2(standalone, FAST / standalone.name)
    (FAST / ".itexe-fast").write_text("1\n", encoding="utf-8")
    (FAST / "使用说明.txt").write_text(INSTRUCTIONS, encoding="utf-8-sig")
    data = FAST / "data"
    data.mkdir(exist_ok=True)
    config = data / "config.json"
    clean_config = json.dumps(template, ensure_ascii=False, indent=2)
    if not config.exists():
        config.write_text(clean_config, encoding="utf-8")
    zip_path = DIST / f"Windows AI助手-v{read_version()}-快速启动版.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in (CONTROLLER, CLIENT):
            for path in sorted((FAST / name).rglob("*")):
                if path.is_file():
                    archive.write(path, f"快速启动版/{path.relative_to(FAST).as_posix()}")
        for name in (standalone.name, ".itexe-fast", "使用说明.txt"):
            archive.write(FAST / name, f"快速启动版/{name}")
        archive.writestr("快速启动版/data/config.json", clean_config)
    print(f"快速启动版：{zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
