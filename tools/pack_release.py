"""组装免安装版发布包（管理端/客户端 exe + 使用说明 + 干净配置模板 + 安装/卸载脚本）并打包 zip。

用法：python tools/pack_release.py
输出：
  dist/Windows AI助手-v<版本>-免安装版.zip
  build/release/Windows AI助手/...（临时组装目录，打包后删除）

安全：zip 里的 data/config.json 必须是不含 api_key 的干净模板（从 build/config_template.json 读取并校验）。
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
PACKAGING = ROOT / "packaging"
STAGE_ROOT = BUILD / "release"
APP_DIR_NAME = "Windows AI助手"


def read_version() -> str:
    """版本号唯一来源：根目录 version.json 的 app 字段。"""
    try:
        data = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
        value = str((data or {}).get("app") or "").strip()
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"无法从 version.json 读取版本号：{exc}") from None
    if not re.match(r"^\d+\.\d+(?:\.\d+)?$", value):
        raise SystemExit(f"version.json 的 app 版本号格式不正确：{value!r}")
    return value


def main() -> int:
    ver = read_version()
    exe_main = DIST / "Windows AI助手-管理端.exe"
    exe_agent = DIST / "Windows AI助手-客户端.exe"
    readme = DIST / "使用说明.txt"
    template_path = BUILD / "config_template.json"
    for p in (exe_main, exe_agent, readme, template_path):
        if not p.exists():
            raise SystemExit(f"缺少构建产物：{p}")
    cfg = json.loads(template_path.read_text(encoding="utf-8"))
    llm = cfg.get("llm") if isinstance(cfg, dict) else None
    if not isinstance(llm, dict) or str(llm.get("api_key") or "").strip():
        raise SystemExit("build/config_template.json 的 llm.api_key 必须为空，禁止把真实密钥打进发布包")
    if not str(llm.get("user_agent") or "").startswith("Windows-AI-Assistant/"):
        raise SystemExit("build/config_template.json 的 User-Agent 必须是默认值 Windows-AI-Assistant/<版本>")

    stage = STAGE_ROOT / APP_DIR_NAME
    if STAGE_ROOT.exists():
        shutil.rmtree(STAGE_ROOT, ignore_errors=True)
    (stage / "data").mkdir(parents=True, exist_ok=True)
    shutil.copy2(exe_main, stage / exe_main.name)
    shutil.copy2(exe_agent, stage / exe_agent.name)
    shutil.copy2(readme, stage / "使用说明.txt")
    (stage / "data" / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    for name in ("安装.cmd", "卸载.cmd", "install.ps1", "uninstall.ps1"):
        src = PACKAGING / name
        if not src.exists():
            raise SystemExit(f"缺少安装脚本：{src}")
        shutil.copy2(src, stage / name)

    # 只覆盖当前版本 zip；历史版本压缩包与旧安装包全部保留
    zip_path = DIST / f"Windows AI助手-v{ver}-免安装版.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file in sorted(stage.rglob("*")):
            if file.is_file():
                arc = f"{APP_DIR_NAME}/{file.relative_to(stage).as_posix()}"
                zf.write(file, arc)
    shutil.rmtree(STAGE_ROOT, ignore_errors=True)
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"zip 已生成：{zip_path}（{size_mb:.1f} MB）")
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            print(f"  {info.filename}  ({info.file_size} bytes)")
    # 发布元数据清单：生成 dist/SHA256SUMS.txt 与 release_manifest.json（可选 ITEXE_SIGN_CMD 签名）
    try:
        import release_manifest
        manifest = release_manifest.write_manifest()
        print(f"发布 SHA256 清单：{len(manifest.get('files') or [])} 个产物"
              + ("（已签名）" if manifest.get("signed") else ""))
    except Exception as exc:  # noqa: BLE001
        print(f"生成发布 SHA256 清单失败（不影响 zip 打包）：{exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
