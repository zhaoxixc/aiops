"""Shared constants and embedded backend assembly for the native build chain."""
from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
OUTPUT = DIST / "原生管理端"
ISCC = BUILD / "inno" / "compiler" / "ISCC.exe"
CSC = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
CLIENT = "Windows AI助手-客户端.exe"
CONTROLLER = "Windows AI助手-管理端.exe"
SETUP_PREFIX = "Windows AI助手-Setup-"


def setup_filename(version: str) -> str:
    return f"{SETUP_PREFIX}{version}.exe"


def build_backend(output: Path = OUTPUT) -> Path:
    """Assemble the embedded Python runtime + backend sources into <output>/backend."""
    backend = (Path(output) / "backend").resolve()
    if backend.parent != Path(output).resolve() or backend.name != "backend":
        raise RuntimeError("后端输出目录不正确")
    if backend.exists():
        shutil.rmtree(backend)
    backend.mkdir(parents=True)
    with zipfile.ZipFile(BUILD / "python-runtime/python-embed.zip") as runtime:
        runtime.extractall(backend)
    shutil.copy2(ROOT / "server.py", backend / "server.py")
    if (ROOT / "version.json").exists():
        shutil.copy2(ROOT / "version.json", backend / "version.json")
    for directory in ("app", "web", "remote_agent"):
        shutil.copytree(ROOT / directory, backend / directory, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return backend
