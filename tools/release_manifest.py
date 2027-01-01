"""生成发布 SHA256 清单（dist/SHA256SUMS.txt 与 dist/release_manifest.json），支持可选外部签名命令。

清单文件来自 release_meta.json 的 latest 产物名及 dist 目录下的当前版本桌面版 exe。
可选签名：设置环境变量 ITEXE_SIGN_CMD（例如 "gpg --detach-sign --yes"），本工具会以清单路径作为
最后一个参数调用该命令；成功后记录签名文件（默认 dist/SHA256SUMS.txt.sig，可用 ITEXE_SIGN_OUTPUT 覆盖）。

用法：python tools/release_manifest.py
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
SUMS_FILE = DIST / "SHA256SUMS.txt"
MANIFEST_FILE = DIST / "release_manifest.json"
META_FILE = ROOT / "release_meta.json"
EXTRA_ARTIFACTS = ("Windows AI助手-管理端.exe", "Windows AI助手-客户端.exe")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_names() -> list[str]:
    names: list[str] = []
    if META_FILE.exists():
        try:
            meta = json.loads(META_FILE.read_text(encoding="utf-8"))
            latest = meta.get("latest") if isinstance(meta, dict) else {}
            if isinstance(latest, dict):
                for value in latest.values():
                    name = str(value or "").strip()
                    if name and name not in names:
                        names.append(name)
        except Exception:  # noqa: BLE001
            pass
    for name in EXTRA_ARTIFACTS:
        if name not in names:
            names.append(name)
    return names


def write_manifest(dist_dir: Path | None = None, sign_cmd: str | None = None) -> dict:
    """扫描发布产物，写出 SHA256SUMS.txt 与 release_manifest.json，返回清单 dict。"""
    dist = Path(dist_dir or DIST)
    dist.mkdir(parents=True, exist_ok=True)
    sums_path = dist / SUMS_FILE.name
    manifest_path = dist / MANIFEST_FILE.name
    files: list[dict] = []
    missing: list[str] = []
    for name in artifact_names():
        path = dist / name
        if not path.is_file():
            missing.append(name)
            continue
        st = path.stat()
        files.append({
            "name": name, "bytes": st.st_size, "sha256": _sha256(path),
            "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })
    lines = [f"{item['sha256']}  {item['name']}" for item in files]
    sums_text = "\r\n".join(lines) + ("\r\n" if lines else "")
    sums_path.write_bytes(sums_text.encode("utf-8"))

    meta = {}
    try:
        if META_FILE.exists():
            meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        meta = {}
    cmd = str(sign_cmd if sign_cmd is not None else os.environ.get("ITEXE_SIGN_CMD") or "").strip()
    signed = False
    sign_error = ""
    sig_path = dist / (os.environ.get("ITEXE_SIGN_OUTPUT") or (sums_path.name + ".sig"))
    if cmd and files:
        try:
            proc = subprocess.run([*shlex.split(cmd), str(sums_path)], cwd=str(dist),
                                  capture_output=True, text=True, timeout=120)
            signed = proc.returncode == 0
            if not signed:
                sign_error = (proc.stderr or proc.stdout or "").strip()[:400]
        except Exception as exc:  # noqa: BLE001
            sign_error = str(exc)[:400]
    elif not cmd:
        signed = sig_path.is_file()
    manifest = {
        "schema": 1,
        "native": str(meta.get("native") or ""),
        "app": str(meta.get("app") or ""),
        "webview2": str(meta.get("webview2") or ""),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "hash_algorithm": "SHA-256",
        "sums_file": SUMS_FILE.name,
        "files": files,
        "missing": missing,
        "signed": bool(signed),
        "signature_file": sig_path.name if signed and sig_path.is_file() else "",
        "sign_command_configured": bool(cmd),
        "sign_error": sign_error,
    }
    manifest_path.write_bytes((json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return manifest


def main() -> int:
    manifest = write_manifest()
    if not manifest["files"]:
        print("未找到可生成清单的发布产物（dist 目录为空或版本不匹配）：" + str(manifest.get("missing")))
        return 1
    print(f"发布清单已生成：{len(manifest['files'])} 个产物 -> {SUMS_FILE.name}, {MANIFEST_FILE.name}")
    for item in manifest["files"]:
        print(f"  {item['sha256']}  {item['name']}  ({item['bytes']} bytes)")
    if manifest.get("missing"):
        print("未找到的产物（已跳过）：" + "、".join(manifest["missing"]))
    if manifest.get("sign_command_configured"):
        print("可选签名：" + ("成功 " + manifest.get("signature_file", "") if manifest.get("signed")
                          else "失败 " + manifest.get("sign_error", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
