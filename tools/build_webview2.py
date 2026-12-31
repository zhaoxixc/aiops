"""Build the WinForms/WebView2 controller, embedded Python backend and installer."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
OUTPUT = DIST / "WebView2管理端"
SDK = BUILD / "webview2-sdk" / "sdk.nupkg"
ISCC = BUILD / "inno" / "compiler" / "ISCC.exe"
CSC = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
CLIENT = "Windows AI助手-客户端.exe"
CONTROLLER = "Windows AI助手-管理端.exe"


def build_host():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(SDK) as sdk:
        for name in ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"):
            (OUTPUT / name).write_bytes(sdk.read(f"lib/net462/{name}"))
        (OUTPUT / "WebView2Loader.dll").write_bytes(sdk.read("runtimes/win-x64/native/WebView2Loader.dll"))
        for name in ("LICENSE.txt", "NOTICE.txt"):
            (OUTPUT / f"WebView2-{name}").write_bytes(sdk.read(name))
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                    f"/out:{OUTPUT / CONTROLLER}", f"/win32icon:{BUILD / 'app.ico'}",
                    f"/win32manifest:{ROOT / 'windows_host/app.manifest'}",
                    "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.Web.Extensions.dll",
                    f"/r:{OUTPUT / 'Microsoft.Web.WebView2.Core.dll'}", f"/r:{OUTPUT / 'Microsoft.Web.WebView2.WinForms.dll'}",
                    str(ROOT / "windows_host/Program.cs")], cwd=ROOT, check=True)


def build_backend(output=OUTPUT):
    backend = (output / "backend").resolve()
    if backend.parent != output.resolve() or backend.name != "backend":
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host-only", action="store_true")
    parser.add_argument("--skip-backend", action="store_true")
    parser.add_argument("--skip-installer", action="store_true")
    parser.add_argument("--test-installer", action="store_true")
    args = parser.parse_args()
    build_host()
    if args.host_only:
        return
    if not args.skip_backend:
        build_backend()
    shutil.copy2(DIST / CLIENT, OUTPUT / CLIENT)
    template = json.loads((BUILD / "config_template.json").read_text(encoding="utf-8"))
    if str(template.get("llm", {}).get("api_key") or "").strip():
        raise SystemExit("发布配置模板不能包含实际 API Key")
    (OUTPUT / "data").mkdir(exist_ok=True)
    if not (OUTPUT / "data/config.json").exists():
        (OUTPUT / "data/config.json").write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUTPUT / "使用说明.txt").write_text("Windows AI助手管理端 v2.0.2\n双击管理端运行，客户端 EXE 可单独发送。\n数据保存在 data 目录，安装时可导入旧 data。\n关闭窗口收纳至托盘，退出请使用菜单。\n", encoding="utf-8-sig")
    if not args.skip_installer:
        subprocess.run([str(ISCC), *(["/DTestBuild=1"] if args.test_installer else []), str(ROOT / "packaging/webview2.iss")], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
