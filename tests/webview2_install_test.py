"""Run the isolated Inno Setup build and verify import, upgrade and retained data."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / "dist" / "Windows AI助手-Setup-Test.exe"
if not SETUP.is_file():
    SETUP = ROOT / "build" / "Windows AI助手-Setup-Test.exe"


def hashes(directory: Path):
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in directory.rglob("*") if p.is_file() and not p.is_symlink()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--actual-data", action="store_true")
    parser.add_argument("--launch", action="store_true", help="启动临时安装的管理端（仅使用合成数据）")
    args = parser.parse_args()
    if args.actual_data and args.launch:
        parser.error("实际数据迁移测试只校验文件，避免连接原有设备")
    with tempfile.TemporaryDirectory(prefix="itexe_install_v2_", ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        target = root / "installed"
        source = ROOT / "dist/data" if args.actual_data else root / "old-data"
        if not args.actual_data:
            (source / "history_images").mkdir(parents=True)
            examples = {"config.json": '{"llm":{"api_key":"SYNTHETIC-KEEP","model":"old"}}',
                        "history.json": '[{"role":"user","content":"旧历史"}]',
                        "ui_state.json": '{"hide_thinking":true}', "report.json": "[]",
                        "history_images/sample.url": "data:image/png;base64,abc"}
            for name, text in examples.items():
                (source / name).write_text(text, encoding="utf-8")
        before = hashes(source)
        assert before and "config.json" in before
        options = [str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/SP-", "/NORESTART", "/NOICONS",
                   f"/DIR={target}", f"/IMPORTDATA={source}", f"/LOG={root / 'install.log'}"]
        uninstaller = None
        try:
            subprocess.run(options, check=True, timeout=120)
            uninstaller = next(target.glob("unins*.exe"))
            assert (target / "Windows AI助手-管理端.exe").is_file()
            assert (target / "Windows AI助手-客户端.exe").is_file()
            assert (target / "backend/pythonw.exe").is_file()
            assert hashes(target / "data") == before
            print(f"PASS copied all {len(before)} data files with unchanged SHA-256 hashes")
            (target / "data/config.json").write_text(json.dumps({"llm": {"api_key": "SYNTHETIC-UPGRADE"}}), encoding="utf-8")
            installed = hashes(target / "data")
            subprocess.run(options, check=True, timeout=120)
            assert hashes(target / "data") == installed
            assert hashes(source) == before
            print("PASS reinstall retained all existing installed data and the source remained unchanged")
            if args.launch:
                from playwright.sync_api import sync_playwright
                from webview2_test import attach, free_port, wait_for
                import exe_test as native
                debug = free_port()
                metrics = root / "startup.json"
                env = os.environ.copy()
                env.update(ITEXE_DATA_DIR=str(target / "data"), ITEXE_ALLOW_MULTI="1", ITEXE_STARTUP_LOG=str(metrics),
                           WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={debug}")
                host = subprocess.Popen([str(target / "Windows AI助手-管理端.exe"), "--allow-multi"], env=env, cwd=target)
                try:
                    with sync_playwright() as pw:
                        browser = attach(pw, debug)
                        assert wait_for(metrics.exists, 35)
                        page = browser.contexts[0].pages[0]
                        assert page.locator(".check-item").count() == 10
                        page.evaluate("window.chrome.webview.postMessage({type:'exit'})")
                        host.wait(timeout=15)
                    print("PASS actual installed application launches, renders all checks and exits")
                finally:
                    native.kill_tree(host)
        finally:
            if uninstaller and uninstaller.exists():
                subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=120)
                assert (target / "data/history.json").is_file()
                print("PASS uninstall retained history")


if __name__ == "__main__":
    main()
