"""Build the native WinForms management app and its per-user installer."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from build_common import ROOT, BUILD, DIST, OUTPUT, CSC, ISCC, CLIENT, CONTROLLER, build_backend
import release_meta
import version_sync

TEST_HOST = "管理端回归测试.exe"
GUIDE_RELEASE_NOTES = ""
GUIDE_RELEASE_NOTES = GUIDE_RELEASE_NOTES + release_meta.guide_release_notes()


def version_info() -> dict:
    """版本号唯一来源：仓库根目录 version.json。"""
    return version_sync.load_versions()


def native_version() -> str:
    return version_sync.native_version()


def write_version_sources():
    """根据 version.json 生成 C# 版本文件与 Inno Setup 版本定义，避免多处手改版本号。"""
    version = native_version()
    parts = (version.split(".") + ["0", "0", "0", "0"])[:4]
    assembly = ".".join(parts)
    cs = (
        "using System.Reflection;\n"
        f'[assembly: AssemblyVersion("{assembly}")]\n'
        f'[assembly: AssemblyFileVersion("{assembly}")]\n'
        "namespace WindowsAIAssistant.Native { internal static class BuildInfo { "
        f'internal const string Version = "{version}"; }} }}\n'
    )
    (BUILD / "NativeVersion.g.cs").write_text(cs, encoding="utf-8")
    (BUILD / "native_version.iss").write_text(f'#define AppVersion "{version}"\n', encoding="utf-8")
    return BUILD / "NativeVersion.g.cs"


def prepare_test_backend():
    """干净检出（无 build/python-runtime 与 dist 后端）时，为 host-only 原生回归准备可运行后端。"""
    backend = OUTPUT / "backend"
    if (backend / "pythonw.exe").exists() and (backend / "server.py").exists():
        return
    runtime = BUILD / "python-runtime/python-embed.zip"
    if runtime.exists():
        build_backend(OUTPUT)
        return
    pyroot = Path(sys.executable).resolve().parent
    backend.mkdir(parents=True, exist_ok=True)
    names = ["pythonw.exe", "python.exe", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"]
    for pattern in ("python3*.dll", "vcruntime140*.dll"):
        for candidate in sorted(pyroot.glob(pattern)):
            if candidate.is_file() and candidate.name not in names:
                names.append(candidate.name)
    for name in names:
        source = pyroot / name
        if source.is_file():
            shutil.copy2(source, backend / name)
    if not (backend / "pythonw.exe").exists() and (backend / "python.exe").exists():
        shutil.copy2(backend / "python.exe", backend / "pythonw.exe")
    dll = next((p for p in backend.glob("python3*.dll") if p.stem != "python3"), None)
    if dll is None:
        raise RuntimeError("未找到当前 Python 解释器 DLL，无法为原生回归准备后端")
    lines = [str(pyroot / "Lib")]
    if (pyroot / "DLLs").is_dir():
        lines.append(str(pyroot / "DLLs"))
    lines.append(str(backend.resolve()))
    (backend / (dll.stem + "._pth")).write_text("\n".join(lines) + "\n", encoding="utf-8")


def sync_backend_sources():
    """把最新 Python 后端/脚本同步到已有 dist 后端目录（开发测试也自动保持一致）。"""
    backend = OUTPUT / "backend"
    if not backend.exists():
        return
    shutil.copy2(ROOT / "server.py", backend / "server.py")
    shutil.copy2(version_sync.VERSION_FILE, backend / "version.json")
    for directory in ("app", "web", "remote_agent"):
        target = backend / directory
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(ROOT / directory, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def build_host(test=False):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    sources = sorted((ROOT / "windows_native").glob("*.cs"))
    sources.append(write_version_sources())
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                    *(["/define:ITEXE_TEST"] if test else []),
                    f"/out:{OUTPUT / (TEST_HOST if test else CONTROLLER)}", f"/win32icon:{BUILD / 'app.ico'}",
                    f"/win32manifest:{ROOT / 'packaging/app.manifest'}",
                    "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.Web.Extensions.dll",
                    *map(str, sources)], cwd=ROOT, check=True)


def write_usage_guide(version: str) -> Path:
    path = OUTPUT / "使用说明.txt"
    text = (
        f"Windows AI助手管理端 v{version}\n"
        "纯原生 WinForms + Direct2D / DirectWrite + 内置 Python 后端。\n"
        "远程协助：把独立客户端 exe 发送给对方运行，再填入连接地址与配对码；也保留 PowerShell 协助脚本作为备用。\n"
        "数据保存在 data 目录，安装时可导入旧 data；卸载默认保留用户数据。\n"
        "关闭主窗口收纳到托盘，退出请使用托盘菜单或主界面退出按钮。\n"
        + GUIDE_RELEASE_NOTES
        + "\n" + release_meta.usage_block() + "\n"
    )
    path.write_text(text, encoding="utf-8-sig")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--host-only", action="store_true")
    parser.add_argument("--skip-backend", action="store_true")
    parser.add_argument("--skip-installer", action="store_true")
    parser.add_argument("--test-host", action="store_true")
    parser.add_argument("--test-installer", action="store_true")
    args = parser.parse_args(argv)
    if args.host_only:
        prepare_test_backend()
    sync_backend_sources()
    build_host(args.test_host)
    if args.host_only:
        errors = version_sync.verify_all(require_dist=False)
        if errors:
            raise SystemExit("构建校验失败：\n" + "\n".join(errors))
        return 0
    if not args.skip_backend:
        build_backend(OUTPUT)
    sync_backend_sources()
    client_source = DIST / CLIENT
    if not client_source.is_file():
        raise SystemExit(f"缺少客户端 exe：{client_source}（请先运行 python tools/build_client.py）")
    shutil.copy2(client_source, OUTPUT / CLIENT)
    template = json.loads((BUILD / "config_template.json").read_text(encoding="utf-8"))
    if str(template.get("llm", {}).get("api_key") or "").strip():
        raise SystemExit("发布配置模板不能包含实际 API Key")
    (OUTPUT / "data").mkdir(exist_ok=True)
    if not (OUTPUT / "data/config.json").exists():
        (OUTPUT / "data/config.json").write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    write_usage_guide(native_version())
    if not args.skip_installer and not args.test_host:
        subprocess.run([str(ISCC), *(["/DTestBuild=1"] if args.test_installer else []), str(ROOT / "packaging/native.iss")], cwd=ROOT, check=True)
    errors = version_sync.verify_all(require_dist=True)
    if errors:
        raise SystemExit("构建校验失败（版本/后端同步）：\n" + "\n".join(errors))
    return 0


if __name__ == "__main__":
    sys.exit(main())
