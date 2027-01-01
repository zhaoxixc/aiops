"""Unified release build: icon/version sync -> client exe -> native installer -> SHA256 manifest."""
from __future__ import annotations

import subprocess
import sys

from build_common import ROOT, BUILD, DIST, setup_filename
import build_client
import build_native
import release_manifest
import version_sync


def ensure_icon() -> None:
    if not (BUILD / "app.ico").is_file():
        subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "tools" / "make_icon.py")], cwd=ROOT, check=True)


def main() -> int:
    ensure_icon()
    version_sync.write_pyinstaller_version_files()
    version_sync.sync_config_template()
    build_client.build_client()
    build_native.main([])
    manifest = release_manifest.write_manifest()
    missing = manifest.get("missing") or []
    if missing:
        raise SystemExit("发布清单存在缺失产物：" + "、".join(missing))
    version = version_sync.native_version()
    setup = DIST / setup_filename(version)
    print("发布构建完成：")
    print(f"  安装包：{setup}")
    print(f"  客户端：{DIST / build_native.CLIENT}")
    print(f"  发布清单：{DIST / 'release_manifest.json'}（{len(manifest.get('files') or [])} 个产物）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
