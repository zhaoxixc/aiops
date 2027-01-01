"""CI 分层入口：把回归测试与静态检查按依赖与耗时分层执行。

用法：
  python tools/ci.py --layer static        # 编码 / 禁用字符 / C# 5 语法 / JSON / 语法编译 / 发布元数据 / 版本生成校验
  python tools/ci.py --layer unit          # 新增安全、数据可靠性、性能回归（无第三方依赖、无需 dist 产物）
  python tools/ci.py --layer backend       # 本地 HTTP 接口与远程协助端到端（round2 + remote）
  python tools/ci.py --layer gui           # Tk 桌面端 / 功能 / SSH 回归（需要先构建 dist 资源）
  python tools/ci.py --layer versions      # v3.0.38 ~ v3.0.58 版本回归 + 设计规范 + 工具回归（需要 dist 资源）
  python tools/ci.py --layer native        # 生成图标 + 测试宿主 + 原生 dialogs / functional 回归
  python tools/ci.py --layer webview2      # WebView2 管理端端到端回归（需要先构建 dist/WebView2管理端）
  python tools/ci.py --layer all           # 依次执行以上全部（缺少 dist 产物时默认跳过并提示，--strict 改为失败）

说明：全新检出仓库时 dist/（被 .gitignore 忽略）不存在，gui / versions / webview2 层默认标记 SKIP；
本地或发布流程先执行构建脚本后即可完整运行，--strict 用于发布前强制要求全部依赖产物存在。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
for extra in (str(ROOT), str(TOOLS)):
    if extra not in sys.path:
        sys.path.insert(0, extra)

LAYERS: dict[str, list[str]] = {
    "static": [],
    "unit": ["security_test.py", "data_reliability_test.py", "performance_test.py"],
    "backend": ["round2_test.py", "remote_test.py"],
    "gui": ["optimization_test.py", "features5_test.py", "desktop_test.py", "ssh_terminal_test.py"],
    "versions": ([f"v{year}_test.py" for year in range(3038, 3059)]
                 + ["design_system_test.py", "tools_test.py"]),
    "webview2": ["webview2_test.py"],
    "native": [],
}
VERSION_TESTS = [f"v{year}_test.py" for year in range(3038, 3059)]
NEEDS_DIST_GUIDE = set(VERSION_TESTS) | {
    "desktop_test.py", "features5_test.py", "ssh_terminal_test.py",
    "design_system_test.py", "tools_test.py",
}
BANNED_GLYPHS = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
BANNED_WORD = "\u540c\u4e8b"
DOC_CRLF = ("README.md", "CHANGELOG.md", "HANDOFF_v3.0.44.md", "HANDOFF_v3.0.45.md", "HANDOFF_v3.0.46.md",
            "HANDOFF_v3.0.47.md", "HANDOFF_v3.0.48.md", "HANDOFF_v3.0.49.md", "HANDOFF_v3.0.50.md",
            "HANDOFF_v3.0.51.md", "HANDOFF_v3.0.52.md", "HANDOFF_v3.0.53.md", "HANDOFF_v3.0.54.md",
            "HANDOFF_v3.0.55.md", "HANDOFF_v3.0.56.md", "HANDOFF_v3.0.57.md", "HANDOFF_v3.0.58.md",
            "dist/使用说明.txt")
BOM_CRLF = ("tools/build_native.py", "remote_agent/pc_remote_agent.ps1")
LF_SOURCES = (
    "app/remote_crypto.py", "app/data_backup.py", "app/secret.py", "app/audit.py", "app/state.py",
    "app/util.py", "app/remote.py", "app/fixes.py", "app/desktop/agent.py", "app/desktop/controller.py",
    "app/agent_bundle.py", "server.py", "release_meta.json", "tools/release_meta.py", "tools/release_manifest.py",
    "tools/pack_release.py", "tools/ci.py", "tests/security_test.py", "tests/data_reliability_test.py",
    "tests/performance_test.py", "windows_native/Operations.cs", "web/app.js",
)
TEXT_EXTS = (".py", ".cs", ".js", ".css", ".html", ".json", ".ps1", ".cmd", ".bat", ".iss", ".manifest",
             ".yml", ".yaml", ".md", ".txt", ".xml", ".config")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _tracked_files() -> list[str]:
    try:
        proc = subprocess.run(["git", "ls-files"], cwd=str(ROOT), capture_output=True, timeout=30)
        if proc.returncode == 0 and proc.stdout.strip():
            return [line for line in proc.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
    except Exception:  # noqa: BLE001
        pass
    skip_dirs = {".git", "build", "dist", "data", "__pycache__", ".venv", "node_modules"}
    files: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in skip_dirs for part in path.relative_to(ROOT).parts):
            continue
        files.append(path.relative_to(ROOT).as_posix())
    return files


def check_hygiene() -> list[str]:
    errors: list[str] = []
    files = _tracked_files()
    for rel in files:
        path = ROOT / rel
        if not path.is_file() or path.suffix.lower() not in TEXT_EXTS:
            continue
        text = _read_text(path)
        hits = [hex(ord(ch)) for ch in BANNED_GLYPHS if ch in text]
        if BANNED_WORD in text:
            hits.append("banned-word")
        if hits:
            errors.append(f"禁用字符/词 {rel}: {','.join(hits)}")
    for rel in DOC_CRLF:
        path = ROOT / rel
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            errors.append(f"文档编码应为 UTF-8 无 BOM + CRLF：{rel}")
    for rel in BOM_CRLF:
        raw = (ROOT / rel).read_bytes()
        if not raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            errors.append(f"文件编码应为 UTF-8 BOM + CRLF：{rel}")
    for rel in LF_SOURCES:
        path = ROOT / rel
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            errors.append(f"源码编码应为 UTF-8 无 BOM + LF：{rel}")
    # C# 5 语法约束（windows_native 全部源码）
    for path in sorted((ROOT / "windows_native").glob("*.cs")):
        src = _read_text(path)
        tokens = [t for t in ("?.", "nameof(", "out var", "out _") if t in src]
        if any(('$"' in line and '@"' not in line) for line in src.splitlines()):
            tokens.append('$"')
        if tokens:
            errors.append(f"C# 5 语法约束不满足 {path.name}: {','.join(tokens)}")
    for rel in ("version.json", "release_meta.json", "app/design_tokens.json"):
        path = ROOT / rel
        if path.exists():
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"JSON 无法解析 {rel}: {exc}")
    # 纯内存语法编译检查（不落盘 __pycache__）
    for folder in ("app", "tools", "tests"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            try:
                compile(path.read_text(encoding="utf-8-sig", errors="replace"), str(path), "exec")
            except SyntaxError as exc:
                errors.append(f"Python 语法错误 {path.relative_to(ROOT).as_posix()}:{exc.lineno}: {exc.msg}")
    for rel in ("server.py", "desktop_controller.py", "desktop_agent.py"):
        try:
            compile((ROOT / rel).read_text(encoding="utf-8-sig", errors="replace"), rel, "exec")
        except SyntaxError as exc:
            errors.append(f"Python 语法错误 {rel}:{exc.lineno}: {exc.msg}")
    return errors


def run_static() -> int:
    print("== CI static 层：静态检查 ==")
    errors = check_hygiene()
    try:
        import version_sync
        version_sync.write_pyinstaller_version_files()
        version_sync.sync_config_template()
        errors.extend(version_sync.verify_generated())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"version_sync 校验异常：{exc}")
    try:
        import release_meta
        errors.extend(release_meta.check())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"release_meta 校验异常：{exc}")
    try:
        from app import remote_crypto, remote  # noqa: F401
        if remote.PROTOCOL_VERSION_V3 != 3:
            errors.append("remote.PROTOCOL_VERSION_V3 应为 3")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"导入远程加密模块失败：{exc}")
    if errors:
        print("static 层失败：")
        for err in errors:
            print("  - " + err)
        return 1
    print("static 层全部通过")
    return 0


def _env() -> dict:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env.setdefault("ITEXE_NO_ELEVATE", "1")
    return env


def _run_step(label: str, args: list[str], timeout: int = 900) -> bool:
    t0 = time.time()
    proc = subprocess.run(args, cwd=str(ROOT), env=_env(), capture_output=True, timeout=timeout)
    out = (proc.stdout + b"\n" + proc.stderr).decode("utf-8", "replace")
    lines = [line for line in out.splitlines() if line.strip()]
    tail = lines[-1][:160] if lines else ""
    ok = proc.returncode == 0
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}  ({time.time() - t0:.1f}s) {tail}")
    if not ok:
        for line in lines[-25:]:
            print("      " + line[:240])
    return ok


def _missing_prereq(test_name: str) -> str:
    if test_name in NEEDS_DIST_GUIDE and not (ROOT / "dist" / "使用说明.txt").exists():
        return "缺少 dist/使用说明.txt（先运行发布构建）"
    if test_name == "webview2_test.py" and not (ROOT / "dist" / "WebView2管理端").exists():
        return "缺少 dist/WebView2管理端（先运行 tools/build_webview2.py）"
    return ""


def run_tests(names: list[str], layer: str, strict: bool) -> int:
    print(f"== CI {layer} 层：{len(names)} 项测试 ==")
    failed = 0
    skipped = 0
    for name in names:
        path = ROOT / "tests" / name
        if not path.is_file():
            print(f"  [FAIL] {name} 不存在")
            failed += 1
            continue
        missing = _missing_prereq(name)
        if missing:
            if strict:
                print(f"  [FAIL] {name}：{missing}（--strict）")
                failed += 1
            else:
                print(f"  [SKIP] {name}：{missing}")
                skipped += 1
            continue
        if not _run_step(name, [sys.executable, "-X", "utf8", str(path)], timeout=900):
            failed += 1
    print(f"{layer} 层完成：通过 {len(names) - failed - skipped} / 失败 {failed} / 跳过 {skipped}")
    return 1 if failed else 0


def _ensure_native_client() -> bool:
    """为原生 functional 回归准备客户端 exe：优先复用已构建产物，缺失时用 PyInstaller 构建。"""
    native_dir = ROOT / "dist" / "原生管理端"
    target = native_dir / "Windows AI助手-客户端.exe"
    if target.exists():
        return True
    source = ROOT / "dist" / "Windows AI助手-客户端.exe"
    if source.exists():
        native_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return True
    try:
        import PyInstaller  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    ok = _run_step(
        "build client exe (PyInstaller)",
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
         "--name", "Windows AI助手-客户端", "--icon", str(ROOT / "build" / "app.ico"),
         "--version-file", str(ROOT / "build" / "version_agent.txt"),
         "--add-data", str(ROOT / "build" / "app.ico") + ";build",
         "--add-data", str(ROOT / "app" / "design_tokens.json") + ";app",
         "--add-data", str(ROOT / "version.json") + ";.",
         "--workpath", str(ROOT / "build" / "pyinstaller-client-work"),
         "--specpath", str(ROOT / "build" / "pyinstaller-client-spec"),
         "--distpath", str(ROOT / "dist"), str(ROOT / "desktop_agent.py")],
        300,
    )
    if ok and source.exists():
        native_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return True
    return False


def run_native() -> int:
    print("== CI native 层：测试宿主构建 + 原生回归 ==")
    csc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not csc.exists():
        print("  [SKIP] 当前环境缺少 .NET Framework csc.exe，跳过原生回归")
        return 0
    if not (ROOT / "build" / "app.ico").exists():
        if not _run_step("tools/make_icon.py", [sys.executable, "-X", "utf8", str(TOOLS / "make_icon.py")], 120):
            return 1
    if not _run_step("version_sync.py", [sys.executable, "-X", "utf8", str(TOOLS / "version_sync.py"), "--no-dist"], 120):
        return 1
    if not _run_step("build_native.py --test-host --host-only",
                     [sys.executable, "-X", "utf8", str(TOOLS / "build_native.py"), "--test-host", "--host-only"], 300):
        return 1
    failed = 0
    exe = ROOT / "dist" / "原生管理端" / "管理端回归测试.exe"
    try:
        if not _run_step("native_regression.py dialogs",
                         [sys.executable, "-X", "utf8", str(ROOT / "tests" / "native_regression.py"), "dialogs"], 600):
            failed += 1
        if _ensure_native_client():
            if not _run_step("native_regression.py functional",
                             [sys.executable, "-X", "utf8", str(ROOT / "tests" / "native_regression.py"), "functional"], 600):
                failed += 1
        else:
            print("  [SKIP] native_regression.py functional：缺少客户端 exe 且未安装 PyInstaller")
    finally:
        try:
            if exe.exists():
                exe.unlink()
        except OSError:
            pass
    print(f"native 层完成：失败 {failed}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="CI 分层运行器")
    parser.add_argument("--layer", nargs="+", default=["all"],
                        help="层：static unit backend gui versions native webview2 all（可同时指定多个）")
    parser.add_argument("--strict", action="store_true", help="缺少 dist 产物时失败而不是跳过")
    parser.add_argument("--list", action="store_true", help="列出各层包含的测试")
    args = parser.parse_args()
    if args.list:
        for name, tests in LAYERS.items():
            print(f"{name}: " + (", ".join(tests) if tests else "(内置步骤)"))
        return 0
    requested: list[str] = []
    for item in args.layer:
        if item == "all":
            requested = list(LAYERS.keys())
            break
        if item not in LAYERS:
            print(f"未知层：{item}（可选：{', '.join(LAYERS)} 或 all）")
            return 2
        if item not in requested:
            requested.append(item)
    rc = 0
    for layer in requested:
        if layer == "static":
            rc = max(rc, run_static())
        elif layer == "native":
            rc = max(rc, run_native())
        else:
            rc = max(rc, run_tests(LAYERS[layer], layer, args.strict))
    return rc


if __name__ == "__main__":
    sys.exit(main())
