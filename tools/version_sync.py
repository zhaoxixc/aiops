"""版本号单一来源与一致性校验。

根目录 version.json 是唯一版本源：
  {"native": "3.0.58", "app": "1.48"}

- native：原生管理端（WinForms）小版本号，构建时生成 build/NativeVersion.g.cs 与 build/native_version.iss；
- app：Python 后端 / Tk 管理端 / 客户端 exe 版本号，构建时生成 PyInstaller 版本资源 build/version_*.txt，
  并同步 build/config_template.json 的默认 User-Agent。

用法：
  python tools/version_sync.py             # 生成版本资源并校验（不强制 dist 后端）
  python tools/version_sync.py --check     # 只校验（含 dist/原生管理端/backend 与源码同步）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
NATIVE_OUTPUT = DIST / "原生管理端"
VERSION_FILE = ROOT / "version.json"
BACKEND_SYNC_ITEMS = ("server.py", "version.json", "app", "web", "remote_agent")

_VERSION_PATTERN = re.compile(r"^\d+\.\d+(?:\.\d+)?$")


def load_versions() -> dict:
    try:
        data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"无法读取 {VERSION_FILE.name}：{exc}") from None
    if not isinstance(data, dict):
        raise SystemExit("version.json 必须是 JSON 对象")
    native = str(data.get("native") or "").strip()
    app = str(data.get("app") or "").strip()
    if not _VERSION_PATTERN.match(native):
        raise SystemExit(f"version.json 的 native 版本号格式不正确：{native!r}")
    if not _VERSION_PATTERN.match(app):
        raise SystemExit(f"version.json 的 app 版本号格式不正确：{app!r}")
    return {"native": native, "app": app}


def native_version() -> str:
    return load_versions()["native"]


def app_version() -> str:
    return load_versions()["app"]


def version_parts(version: str) -> tuple[int, int, int, int]:
    parts = [int(x) for x in str(version).split(".")]
    while len(parts) < 4:
        parts.append(0)
    return (parts[0], parts[1], parts[2], parts[3])


def _pyinstaller_version_text(version: str, description: str, internal: str, original: str) -> str:
    a, b, c, d = version_parts(version)
    return (
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers=({a}, {b}, {c}, {d}),\n"
        f"    prodvers=({a}, {b}, {c}, {d}),\n"
        "    mask=0x3f,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo([\n"
        "      StringTable(\n"
        "        '080404B0',\n"
        "        [\n"
        "          StringStruct('CompanyName', 'Windows AI助手'),\n"
        f"          StringStruct('FileDescription', '{description}'),\n"
        f"          StringStruct('FileVersion', '{version}'),\n"
        f"          StringStruct('InternalName', '{internal}'),\n"
        "          StringStruct('LegalCopyright', 'Windows AI助手'),\n"
        f"          StringStruct('OriginalFilename', '{original}'),\n"
        "          StringStruct('ProductName', 'Windows AI助手'),\n"
        f"          StringStruct('ProductVersion', '{version}')\n"
        "        ]\n"
        "      )\n"
        "    ]),\n"
        "    VarFileInfo([VarStruct('Translation', [2052, 1200])])\n"
        "  ]\n"
        ")\n"
    )


def write_pyinstaller_version_files() -> list[Path]:
    version = app_version()
    BUILD.mkdir(parents=True, exist_ok=True)
    targets = (
        ("version_controller.txt", "Windows AI助手-管理端", "Windows AI助手-管理端", "Windows AI助手-管理端.exe"),
        ("version_agent.txt", "Windows AI助手-客户端", "Windows AI助手-客户端", "Windows AI助手-客户端.exe"),
    )
    written: list[Path] = []
    for name, description, internal, original in targets:
        path = BUILD / name
        text = _pyinstaller_version_text(version, description, internal, original)
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


def sync_config_template() -> None:
    """保持发布配置模板的默认 User-Agent 与 app 版本一致（模板中 api_key 必须为空）。"""
    path = BUILD / "config_template.json"
    if not path.exists():
        return
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    llm = cfg.get("llm") if isinstance(cfg, dict) else None
    if not isinstance(llm, dict):
        return
    wanted = f"Windows-AI-Assistant/{app_version()}"
    if llm.get("user_agent") != wanted:
        llm["user_agent"] = wanted
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _scan_tree(src_dir: Path, dst_dir: Path) -> list[str]:
    """比较源码与 dist 后端目录（忽略 Python 缓存）。"""
    errors: list[str] = []
    if not dst_dir.is_dir():
        return [f"dist 后端缺少目录：{dst_dir}"]
    src_files: dict[str, Path] = {}
    for p in src_dir.rglob("*"):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        src_files[p.relative_to(src_dir).as_posix()] = p
    dst_files: dict[str, Path] = {}
    for p in dst_dir.rglob("*"):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        dst_files[p.relative_to(dst_dir).as_posix()] = p
    for rel in sorted(set(src_files) | set(dst_files)):
        a, b = src_files.get(rel), dst_files.get(rel)
        if a is None:
            errors.append(f"dist 后端存在源码没有的旧文件：{dst_dir.name}/{rel}")
        elif b is None:
            errors.append(f"dist 后端缺少文件：{dst_dir.name}/{rel}")
        else:
            try:
                if a.read_bytes() != b.read_bytes():
                    errors.append(f"dist 后端文件未同步：{dst_dir.name}/{rel}")
            except OSError as exc:
                errors.append(f"无法比较 {dst_dir.name}/{rel}：{exc}")
    return errors


def verify_dist_backend(require: bool = False) -> list[str]:
    backend = NATIVE_OUTPUT / "backend"
    if not backend.exists():
        return ["dist 后端目录不存在：dist/原生管理端/backend（请先运行 tools/build_native.py）"] if require else []
    errors: list[str] = []
    for item in BACKEND_SYNC_ITEMS:
        src = ROOT / item
        dst = backend / item
        if src.is_dir():
            errors.extend(_scan_tree(src, dst))
        elif not dst.is_file():
            errors.append(f"dist 后端缺少文件：{item}")
        else:
            try:
                if src.read_bytes() != dst.read_bytes():
                    errors.append(f"dist 后端文件未同步：{item}")
            except OSError as exc:
                errors.append(f"无法比较 {item}：{exc}")
    return errors


def verify_generated() -> list[str]:
    versions = load_versions()
    native, app = versions["native"], versions["app"]
    errors: list[str] = []

    # 1) app/__init__.py 的回退版本必须与 version.json 一致（version.json 缺失时才使用回退值）
    init_text = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'_FALLBACK_VERSION\s*=\s*"([^"]+)"', init_text)
    if not m or m.group(1) != app:
        errors.append(f"app/__init__.py 回退版本与 version.json 不一致（应为 {app}）")

    # 2) build/NativeVersion.g.cs 与 build/native_version.iss
    cs = BUILD / "NativeVersion.g.cs"
    if cs.exists():
        text = cs.read_text(encoding="utf-8")
        if f'internal const string Version = "{native}";' not in text:
            errors.append(f"build/NativeVersion.g.cs 版本不是 {native}（请重新运行 tools/build_native.py）")
        a, b, c, d = version_parts(native)
        if f'AssemblyVersion("{a}.{b}.{c}.{d}")' not in text:
            errors.append("build/NativeVersion.g.cs 的 AssemblyVersion 与 version.json 不一致")
    iss = BUILD / "native_version.iss"
    if iss.exists():
        if f'#define AppVersion "{native}"' not in iss.read_text(encoding="utf-8"):
            errors.append(f"build/native_version.iss 版本不是 {native}")

    # 3) PyInstaller 版本资源
    for name, label in (("version_controller.txt", "管理端"), ("version_agent.txt", "客户端")):
        path = BUILD / name
        if not path.exists():
            errors.append(f"缺少 build/{name}（请运行 python tools/version_sync.py）")
            continue
        text = path.read_text(encoding="utf-8")
        a, b, c, d = version_parts(app)
        if f"filevers=({a}, {b}, {c}, {d})" not in text or f"StringStruct('FileVersion', '{app}')" not in text:
            errors.append(f"build/{name} 版本不是 {app}（{label}）")

    # 4) 配置模板默认 User-Agent
    template = BUILD / "config_template.json"
    if template.exists():
        try:
            cfg = json.loads(template.read_text(encoding="utf-8"))
            ua = str(((cfg or {}).get("llm") or {}).get("user_agent") or "")
            if ua != f"Windows-AI-Assistant/{app}":
                errors.append(f"build/config_template.json 的 User-Agent 应为 Windows-AI-Assistant/{app}（当前 {ua!r}）")
            if str(((cfg or {}).get("llm") or {}).get("api_key") or "").strip():
                errors.append("build/config_template.json 不能包含实际 API Key")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"build/config_template.json 无法解析：{exc}")

    # 5) 顶层硬编码版本残留检查（Program.cs / native.iss 不再写死版本号）
    program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8")
    if re.search(r'internal const string Version = "\d+\.\d+', program):
        errors.append("windows_native/Program.cs 仍硬编码版本号（应使用 BuildInfo.Version）")
    iss_src = (ROOT / "packaging" / "native.iss").read_text(encoding="utf-8")
    if re.search(r"^AppVersion=\d", iss_src, re.M) or re.search(r'#define\s+AppVersion\s+"\d', iss_src):
        errors.append("packaging/native.iss 仍硬编码 AppVersion（应只来自 build/native_version.iss）")
    return errors


def verify_all(require_dist: bool = False) -> list[str]:
    return verify_generated() + verify_dist_backend(require=require_dist)


def _report(errors: list[str], title: str) -> int:
    if errors:
        print(title)
        for err in errors:
            print("  - " + err)
        return 1
    versions = load_versions()
    print(f"版本一致：native={versions['native']}  app={versions['app']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="生成/校验版本资源")
    parser.add_argument("--check", action="store_true", help="只校验，不写入生成文件")
    parser.add_argument("--no-dist", action="store_true", help="不校验 dist/原生管理端/backend 同步")
    args = parser.parse_args()
    if not args.check:
        write_pyinstaller_version_files()
        sync_config_template()
    errors = verify_generated()
    if not args.no_dist:
        errors += verify_dist_backend(require=False)
    return _report(errors, "版本或 dist 后端同步校验失败：")


if __name__ == "__main__":
    sys.exit(main())
