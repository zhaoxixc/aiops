"""Exercise the actual WinForms/WebView2 desktop, Python backend, and standalone client."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

import exe_test as native

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dist" / "WebView2管理端"
HOST = APP / "Windows AI助手-管理端.exe"
CLIENT = APP / "Windows AI助手-客户端.exe"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(predicate, timeout=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.1)
    return False


def start_host(data, debug, metrics):
    env = os.environ.copy()
    env.update(ITEXE_DATA_DIR=str(data), ITEXE_ALLOW_MULTI="1", ITEXE_STARTUP_LOG=str(metrics),
               ITEXE_SSH_EXE=str(ROOT / "tests" / "fake_ssh.py"),
               ITEXE_QUICK_TOOLS_DRY_RUN="1", ITEXE_OPEN_URL_DRY_RUN="1",
               WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={debug}")
    return subprocess.Popen([str(HOST), "--allow-multi"], cwd=APP, env=env)


def attach(playwright, port, timeout=35):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            return playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=1000)
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("WebView2 CDP connection unavailable")


def api(page, path):
    return page.evaluate("async url => { const r = await fetch(url); if (!r.ok) throw Error(r.status); return r.json(); }", path)


def save_native_dialog(pid: int, target: Path, capture: list | None = None):
    """Drive only the native file dialog owned by the test process (capture default file name if provided)."""
    from ctypes import wintypes as wt
    user32 = native._user32_typed()
    handles = []

    def find_dialog():
        for hwnd, title, *_ in native.list_windows():
            if native._window_pid(hwnd) != pid:
                continue
            name = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, name, len(name))
            if name.value == "#32770" and ("另存" in title or "保存" in title or "Save" in title):
                handles.append(hwnd)
                return True
        return False

    assert wait_for(find_dialog, 20), "native save dialog did not appear"
    dialog = handles[0]
    send = user32.SendMessageW
    send.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    send.restype = ctypes.c_ssize_t
    user32.GetDlgCtrlID.argtypes = [wt.HWND]
    user32.GetDlgCtrlID.restype = ctypes.c_int
    user32.GetDlgItem.argtypes = [wt.HWND, ctypes.c_int]
    user32.GetDlgItem.restype = wt.HWND
    callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user32.EnumChildWindows.argtypes = [wt.HWND, callback, wt.LPARAM]
    edits = []

    @callback
    def collect(hwnd, _):
        name = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, name, len(name))
        control_id = user32.GetDlgCtrlID(hwnd)
        if name.value == "Edit" and control_id in (1001, 1148):
            value = ctypes.create_unicode_buffer(1024)
            send(hwnd, 0x000D, len(value), ctypes.addressof(value))  # WM_GETTEXT
            edits.append((hwnd, value.value))
        return True

    user32.EnumChildWindows(dialog, collect, 0)
    matching = [(hwnd, text) for hwnd, text in edits if text.lower().endswith(target.suffix.lower())]
    assert matching, "test file name edit control could not be identified"
    if capture is not None:
        capture.append(matching[0][1])
    value = ctypes.create_unicode_buffer(str(target))
    assert send(matching[0][0], 0x000C, 0, ctypes.addressof(value))  # WM_SETTEXT
    button = user32.GetDlgItem(dialog, 1)
    user32.PostMessageW(dialog, 0x0111, 1, int(button or 0))  # WM_COMMAND / IDOK

    def readable():
        try:
            with target.open("rb") as stream:
                return bool(stream.read(1))
        except (FileNotFoundError, PermissionError):
            return False

    assert wait_for(readable, 60), str(target)


def main():
    from app import remote

    with tempfile.TemporaryDirectory(prefix="itexe_webview2_test_", ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        data = root / "data"
        data.mkdir()
        client_data = root / "client-data"
        client_data.mkdir()
        mock_port, agent_port, debug = free_port(), free_port(), free_port()
        code = "WEB2-1234-5678"
        config = {"llm": {"base_url": f"http://127.0.0.1:{mock_port}/v1", "api_key": "", "model": "mock-model", "timeout": 90}}
        (data / "config.json").write_text(json.dumps(config), encoding="utf-8")
        old_history = [{"role": "user", "content": "旧版用户消息"}, {"role": "assistant", "content": "旧版回复"}]
        (data / "history.json").write_text(json.dumps(old_history, ensure_ascii=False), encoding="utf-8")
        (data / "ui_state.json").write_text('{"active_device":"local","hide_thinking":true}', encoding="utf-8")
        attachment = root / "diagnostic.txt"
        attachment.write_text("测试附件：旧版数据正常", encoding="utf-8")
        png = root / "sample.png"
        png.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR5cAAAAASUVORK5CYII="))
        procs = []
        try:
            procs.append(subprocess.Popen([sys.executable, str(ROOT / "tests/mock_llm.py"), str(mock_port)], stdout=subprocess.DEVNULL))
            env = os.environ.copy(); env["ITEXE_DATA_DIR"] = str(client_data)
            env["ITEXE_DESKTOP_AUTO_ALLOW"] = "1"
            env["ITEXE_AUTOSTART_DISABLE"] = "1"
            procs.append(subprocess.Popen([str(CLIENT), "--no-elevate", "--port", str(agent_port), "--code", code], env=env, cwd=APP))
            assert native.wait_port(mock_port) and native.wait_port(agent_port)
            device = {"host": "127.0.0.1", "port": agent_port, "code": code}
            assert remote.ping(device)["port"] == agent_port
            begin = time.perf_counter()
            host = start_host(data, debug, root / "startup.json")
            procs.append(host)
            with sync_playwright() as pw:
                browser = attach(pw, debug)
                assert wait_for(lambda: (root / "startup.json").exists(), 35)
                elapsed = time.perf_counter() - begin
                page = browser.contexts[0].pages[0]
                page.on("dialog", lambda dialog: dialog.accept())
                page.on("pageerror", lambda err: print("PAGEERROR:", err, flush=True))
                expect(page.locator(".check-item")).to_have_count(10)
                expect(page.locator("#modelPill")).to_have_text("mock-model")
                expect(page.locator("#hideThinking")).to_be_checked()
                assert json.loads((data / "history.json").read_text(encoding="utf-8")) == old_history
                print("PASS 首屏、旧配置、旧对话、隐藏思考偏好；启动秒数", round(elapsed, 2))
                try:
                    urllib.request.urlopen(page.url + "api/config", timeout=3)
                    raise AssertionError("desktop API accepted an unauthenticated browser")
                except urllib.error.HTTPError as error:
                    assert error.code == 403
                print("PASS 本机 API 会话隔离")

                page.locator("#btnSettings").click()
                expect(page.locator("#cfgModel")).to_have_value("mock-model")
                page.locator("#cfgTemp").fill("0")
                page.locator("#btnTestLLM").click()
                expect(page.locator("#cfgTestResult")).to_contain_text("连接成功", timeout=20000)
                expect(page.locator("#cfgTemp")).to_have_value("0")
                with page.expect_response(lambda response: response.url.endswith('/api/config') and response.request.method == 'PUT') as saved:
                    page.locator("#btnSaveSettings").click()
                assert saved.value.ok, saved.value.status
                assert wait_for(lambda: json.loads((data / "config.json").read_text())["llm"].get("temperature") == 0)

                page.locator("#hideThinking").uncheck()
                assert wait_for(lambda: not json.loads((data / "ui_state.json").read_text())['hide_thinking'])
                page.locator("#btnCollapseSidebar").click()
                expect(page.locator("#app")).to_have_class("app left-closed")
                page.locator("#btnExpandSidebar").click()
                page.locator("#btnClear").click()
                expect(page.locator(".welcome")).to_be_visible()
                assert wait_for(lambda: json.loads((data / "history.json").read_text()) == [])

                page.locator("#btnConnectColleague").click()
                expect(page.locator("#connectOptionExe")).to_be_visible()
                expect(page.locator("#connectOptionScript")).to_be_visible()
                expect(page.locator("#connectModal .connect-option")).to_have_count(2)
                expect(page.locator("#connectModal .connect-download")).to_have_count(0)
                expect(page.locator("#connectOptionExe")).to_contain_text("独立客户端 EXE（推荐）")
                expect(page.locator("#btnDownloadAgentExe")).to_contain_text("保存客户端 EXE")
                expect(page.locator("#btnDownloadAgent")).to_contain_text("保存协助脚本 ZIP")
                expect(page.locator("#btnDownloadAgentExe")).to_be_visible()
                page.locator("#btnDownloadAgentExe").click()
                exported_client = root / "exported-client.exe"
                save_native_dialog(host.pid, exported_client)
                assert wait_for(lambda: exported_client.stat().st_size == CLIENT.stat().st_size, 10)
                assert exported_client.read_bytes() == CLIENT.read_bytes()
                page.locator("#connAddr").fill(f"127.0.0.1:{agent_port}")
                page.locator("#connCode").fill(code)
                page.locator("#connName").fill("回归测试电脑")
                page.locator("#btnDoConnect").click()
                expect(page.locator("#topHost")).to_contain_text("回归测试电脑", timeout=15000)
                expect(page.locator(".device-card.remote")).to_have_count(1)
                page.locator("#deviceSearch").fill("回归测试")
                expect(page.locator("#deviceCount")).to_contain_text("匹配 1 台")
                page.locator("#deviceSearch").fill("")
                page.locator("#btnManageGroups").click()
                page.locator("#groupNewName").fill("测试分组")
                page.locator("#btnCreateGroup").click()
                expect(page.locator("#groupList .group-name")).to_have_text("测试分组")
                page.locator("#btnCloseGroups").click()
                page.locator('.device-card.remote [data-act="group"]').click()
                page.locator("#groupList .group-pick").filter(has_text="测试分组").click()
                expect(page.locator(".device-group-tag")).to_contain_text("测试分组")
                page.locator("#btnCloseGroups").click()
                page.locator('.device-card.remote [data-act="disconnect"]').click()
                expect(page.locator('.device-card.remote [data-act="reconnect"]')).to_be_visible()
                page.locator('.device-card.remote [data-act="reconnect"]').click()
                expect(page.locator("#topHost")).to_contain_text("回归测试电脑", timeout=15000)
                print("PASS 模型设置、单文件客户端另存、远程连接、搜索、分组、断开重连")

                # v3.0.51 数据维护弹窗（模型设置 → 数据维护…）：布局整理（统计卡片通栏 / 5 列等宽清理按钮 / 底栏分组）+ 全部按钮功能端到端
                mt_tmp = data / "tmp" / "web-maint-probe.tmp"
                mt_tmp.parent.mkdir(parents=True, exist_ok=True)
                mt_tmp.write_bytes(b"tmp")
                mt_shot = data / "screenshots" / "web-maint-old.png"
                mt_shot.parent.mkdir(parents=True, exist_ok=True)
                mt_shot.write_bytes(b"old-shot")
                _mt_old_shot = time.time() - 40 * 86400
                os.utime(mt_shot, (_mt_old_shot, _mt_old_shot))
                mt_host = data / "hostinfo" / "web-maint-old.txt"
                mt_host.parent.mkdir(parents=True, exist_ok=True)
                mt_host.write_bytes(b"old-host")
                _mt_old_host = time.time() - 200 * 86400
                os.utime(mt_host, (_mt_old_host, _mt_old_host))
                mt_bak = data / "backups" / "web-maint-old-backup"
                mt_bak.mkdir(parents=True, exist_ok=True)
                (mt_bak / "snap.txt").write_bytes(b"snap")
                _mt_old_bak = time.time() - 200 * 86400
                os.utime(mt_bak, (_mt_old_bak, _mt_old_bak))
                mt_log = data / "server.log"
                mt_log.write_bytes(b"L" * (2 * 1024 * 1024 + 64))
                page.locator("#btnSettings").click()
                expect(page.locator("#settingsModal")).to_be_visible()
                page.locator("#btnOpenMaintenance").click()
                expect(page.locator("#maintenanceModal")).to_be_visible()
                expect(page.locator("#maintenanceModal .modal.maint-modal")).to_be_visible()
                expect(page.locator("#maintStats .maint-stat")).to_have_count(7, timeout=15000)
                # v3.0.58 设计规范：弹窗入场动效 180ms（dsModalIn scale .985 -> 1），等待动效结束再量取几何尺寸
                page.wait_for_timeout(280)
                mt_geo = page.evaluate("""() => {
                    const modal = document.querySelector('#maintenanceModal .modal');
                    const mr = modal.getBoundingClientRect();
                    const statsBox = document.getElementById('maintStats');
                    const stats = Array.from(statsBox.querySelectorAll('.maint-stat'));
                    const sr = stats.map((el) => el.getBoundingClientRect());
                    const cleanRow = document.querySelector('#maintenanceModal .maint-clean-row');
                    const cr = cleanRow.getBoundingClientRect();
                    const cleanBtns = Array.from(cleanRow.querySelectorAll('button'));
                    const cbr = cleanBtns.map((b) => b.getBoundingClientRect());
                    const ids = ['btnOpenDataDir', 'btnMaintAudit', 'btnSavePolicy', 'btnCloseMaintenance2'];
                    const fr = ids.map((id) => document.getElementById(id).getBoundingClientRect());
                    const foot = document.querySelector('#maintenanceModal .modal-foot').getBoundingClientRect();
                    const bodyRect = document.querySelector('#maintenanceModal .modal-body').getBoundingClientRect();
                    const result = document.getElementById('maintResult').getBoundingClientRect();
                    return {
                        modalW: Math.round(mr.width),
                        statsN: stats.length,
                        wideLast: stats[stats.length - 1].classList.contains('maint-wide'),
                        wideW: Math.round(sr[sr.length - 1].width),
                        statW: Math.round(sr[0].width),
                        statsBoxW: Math.round(statsBox.getBoundingClientRect().width),
                        cleanN: cleanBtns.length,
                        cleanTops: cbr.map((r) => Math.round(r.top)),
                        cleanWidths: cbr.map((r) => Math.round(r.width)),
                        cleanLeftGap: Math.round(cbr[0].left - cr.left),
                        cleanRightGap: Math.round(cr.right - cbr[cbr.length - 1].right),
                        cleanGaps: cbr.slice(1).map((r, i) => Math.round(r.left - cbr[i].right)),
                        cleanRowLeft: Math.round(cr.left - bodyRect.left),
                        footSameRow: Math.max(...fr.map((r) => r.top)) - Math.min(...fr.map((r) => r.top)) <= 1,
                        footGapLeft: Math.round(fr[1].left - fr[0].right),
                        footEdgeLeft: Math.round(fr[0].left - foot.left),
                        footEdgeRight: Math.round(foot.right - fr[3].right),
                        footGapRight: Math.round(fr[3].left - fr[2].right),
                        footSpacer: Math.round(fr[2].left - fr[1].right),
                        footBelowClean: foot.top >= cleanRow.getBoundingClientRect().bottom && result.top >= cr.bottom,
                    };
                }""")
                assert mt_geo["modalW"] == 740, mt_geo
                assert mt_geo["statsN"] == 7 and mt_geo["wideLast"] is True, mt_geo
                assert mt_geo["wideW"] >= mt_geo["statsBoxW"] - 2 and mt_geo["wideW"] >= mt_geo["statW"] * 1.8, mt_geo
                assert mt_geo["cleanN"] == 5, mt_geo
                assert max(mt_geo["cleanTops"]) - min(mt_geo["cleanTops"]) <= 1, mt_geo
                assert max(mt_geo["cleanWidths"]) - min(mt_geo["cleanWidths"]) <= 1 and min(mt_geo["cleanWidths"]) >= 110, mt_geo
                assert mt_geo["cleanLeftGap"] <= 2 and mt_geo["cleanRightGap"] <= 2, mt_geo
                assert all(6 <= g <= 10 for g in mt_geo["cleanGaps"]) and mt_geo["cleanRowLeft"] <= 24, mt_geo
                assert mt_geo["footSameRow"] is True and mt_geo["footBelowClean"] is True, mt_geo
                assert 6 <= mt_geo["footGapLeft"] <= 10 and mt_geo["footEdgeLeft"] <= 24, mt_geo
                assert mt_geo["footEdgeRight"] <= 24 and 6 <= mt_geo["footGapRight"] <= 10, mt_geo
                assert mt_geo["footSpacer"] > 100, mt_geo
                print("PASS 数据维护弹窗布局（v3.0.51）：弹窗 740px，统计卡片 7 项且运行日志通栏，分类清理 5 按钮同行等宽铺满，底栏左侧 打开数据目录/远程审计… 与右侧 保存保留策略/关闭 分组对齐")
                # 保存保留策略（旧备份保留 95 天、至少保留 0 个，便于验证过期旧备份清理）
                page.locator("#maintKeepDays").fill("95")
                page.locator("#maintKeepLatest").fill("0")
                page.locator("#btnSavePolicy").click()
                expect(page.locator("#maintResult")).to_contain_text("保留策略已保存", timeout=15000)
                assert wait_for(lambda: api(page, "/api/maintenance")["policy"].get("backup_keep_days") == 95
                                and api(page, "/api/maintenance")["policy"].get("backup_keep_latest") == 0, 10)
                # 清理临时文件 / 旧截图 / 主机信息 / 轮转超限日志 / 一键清理旧备份
                page.locator("#btnCleanupTmp").click()
                expect(page.locator("#maintResult")).to_contain_text("清理完成：临时文件", timeout=20000)
                assert wait_for(lambda: not mt_tmp.exists(), 5)
                page.locator("#btnCleanupScreenshots").click()
                expect(page.locator("#maintResult")).to_contain_text("清理完成：旧截图", timeout=20000)
                assert wait_for(lambda: not mt_shot.exists(), 5)
                page.locator("#btnCleanupHostinfo").click()
                expect(page.locator("#maintResult")).to_contain_text("清理完成：主机信息", timeout=20000)
                assert wait_for(lambda: not mt_host.exists(), 5)
                page.locator("#btnRotateLogs").click()
                expect(page.locator("#maintResult")).to_contain_text("清理完成：日志轮转 1 个", timeout=20000)
                page.locator("#btnCleanupBackups").click()
                expect(page.locator("#maintResult")).to_contain_text("清理完成：清理旧备份 1 个", timeout=20000)
                assert wait_for(lambda: not mt_bak.exists(), 5)
                print("PASS 数据维护按钮功能（v3.0.51）：保存保留策略持久化，清理临时文件 / 旧截图 / 主机信息 / 轮转超限日志 / 一键清理旧备份均预览确认并完成清理（探针删除）")
                # 远程审计入口 + Esc 按弹窗叠加顺序关闭（远程审计 → 数据维护 → 模型设置）
                page.locator("#btnMaintAudit").click()
                expect(page.locator("#auditModal")).to_be_visible()
                expect(page.locator("#maintenanceModal")).to_be_visible()
                page.keyboard.press("Escape")
                expect(page.locator("#auditModal")).to_be_hidden()
                expect(page.locator("#maintenanceModal")).to_be_visible()
                expect(page.locator("#settingsModal")).to_be_visible()
                page.keyboard.press("Escape")
                expect(page.locator("#maintenanceModal")).to_be_hidden()
                expect(page.locator("#settingsModal")).to_be_visible()
                page.keyboard.press("Escape")
                expect(page.locator("#settingsModal")).to_be_hidden()
                print("PASS 数据维护远程审计入口与 Esc 叠加关闭顺序（v3.0.51）：远程审计 → 数据维护 → 模型设置逐层关闭")

                page.locator('[data-id="overview"]').click()
                expect(page.locator(".check-card:not(.loading)")).to_be_visible(timeout=90000)
                page.locator('#mainTabs [data-tab="cmd"]').click()
                page.locator("#cmdInput").fill("Write-Output 'webview2 command ok'")
                page.locator("#cmdRun").click()
                expect(page.locator("#remoteCmdConfirmModal")).to_be_visible()
                expect(page.locator("#remoteCmdConfirmDetail")).to_contain_text("执行目标")
                expect(page.locator("#remoteCmdConfirmDetail")).to_contain_text("权限")
                expect(page.locator("#remoteCmdDontAsk")).not_to_be_checked()
                page.locator("#btnRemoteCmdOk").click()
                expect(page.locator("#cmdOutput")).to_contain_text("webview2 command ok", timeout=30000)
                # 未勾选「本次连接不再提示」时，再次执行仍然弹出确认
                page.locator("#cmdInput").fill("Write-Output 'webview2 command second'")
                page.locator("#cmdRun").click()
                expect(page.locator("#remoteCmdConfirmModal")).to_be_visible()
                page.locator("#remoteCmdDontAsk").check()
                page.locator("#btnRemoteCmdOk").click()
                expect(page.locator("#cmdOutput")).to_contain_text("webview2 command second", timeout=30000)
                # 勾选后本次连接内不再提示
                page.locator("#cmdInput").fill("Write-Output 'webview2 command third'")
                page.locator("#cmdRun").click()
                expect(page.locator("#cmdOutput")).to_contain_text("webview2 command third", timeout=30000)
                expect(page.locator("#remoteCmdConfirmModal")).to_be_hidden()
                # v3.0.41：「AI诊断」右侧紧跟「导出报告」，「新会话」紧随其后；SSH 终端与远程审计入口已移出侧栏
                tab_geo = page.evaluate("""() => {
                    const tabs = Array.from(document.querySelectorAll('#mainTabs .tab')).map(b => {
                        const r = b.getBoundingClientRect();
                        return { tab: b.dataset.tab, text: b.textContent.trim(), x: Math.round(r.x), y: Math.round(r.y) };
                    });
                    const mainTabs = document.getElementById('mainTabs');
                    const chatTab = document.querySelector('#mainTabs [data-tab="chat"]').getBoundingClientRect();
                    const reportBtn = document.getElementById('btnReport');
                    const reportRect = reportBtn.getBoundingClientRect();
                    const clearBtn = document.getElementById('btnClear');
                    const clearRect = clearBtn.getBoundingClientRect();
                    const cmdTab = document.querySelector('#mainTabs [data-tab="cmd"]').getBoundingClientRect();
                    const side = ['btnAudit','btnExit','btnClearReport'].map(id => {
                        const el = document.getElementById(id);
                        const r = el ? el.getBoundingClientRect() : null;
                        return { id: id, x: r ? Math.round(r.x) : -1, y: r ? Math.round(r.y) : -1, w: r ? Math.round(r.width) : -1 };
                    });
                    const maintAudit = document.querySelector('#maintenanceModal #btnMaintAudit');
                    return { tabs: tabs, hasLarge: !!document.getElementById('btnLarge'), side: side, hasOld: !!document.getElementById('btnSshTerminal'),
                             reportInTabs: mainTabs.contains(reportBtn), clearInTabs: mainTabs.contains(clearBtn),
                             chatRight: Math.round(chatTab.right), reportX: Math.round(reportRect.x), reportRight: Math.round(reportRect.right),
                             clearX: Math.round(clearRect.x), clearRight: Math.round(clearRect.right), cmdX: Math.round(cmdTab.x),
                             maintAudit: !!(maintAudit && maintAudit.textContent.includes('远程审计')) };
                }""")
                assert [t["text"] for t in tab_geo["tabs"]] == ["AI诊断", "命令行", "SSH 终端"], tab_geo
                ssh_tab_geo = tab_geo["tabs"][2]
                assert tab_geo["tabs"][1]["x"] < ssh_tab_geo["x"], tab_geo
                assert tab_geo["hasLarge"] is False, tab_geo
                assert tab_geo["hasOld"] is False, tab_geo
                assert tab_geo["reportInTabs"] and tab_geo["chatRight"] <= tab_geo["reportX"] + 1, tab_geo
                assert tab_geo["clearInTabs"] and tab_geo["reportRight"] <= tab_geo["clearX"] + 1, tab_geo
                assert tab_geo["clearRight"] <= tab_geo["cmdX"] + 1, tab_geo
                assert tab_geo["maintAudit"] is True, tab_geo
                side = {item["id"]: item for item in tab_geo["side"]}
                assert side["btnAudit"]["x"] == -1, side
                assert side["btnExit"]["y"] == side["btnClearReport"]["y"] and side["btnExit"]["x"] < side["btnClearReport"]["x"], side
                print("PASS 主界面顶栏（v3.0.41）：「AI诊断」右侧紧跟「导出报告」，「新会话」紧随其后，「SSH 终端」位于「命令行」之后；左侧栏已移除 SSH 终端与远程审计（远程审计入口在模型设置→数据维护）")
                # v3.0.41 开发者信息弹窗：双击绿底 AI 品牌图标弹出两行文案；欢迎页 AI 图标模板与委托监听保持一致
                page.locator(".brand-logo").dblclick()
                expect(page.locator("#devInfoModal")).to_be_visible()
                expect(page.locator("#devInfoVersion")).to_have_text("v1.48")
                assert page.locator("#devInfoModal .dev-info-line").all_inner_texts() == [
                    "开发者：一颗种子", "联系方式：fudanwuxi@126.com", "版本信息：v1.48"]
                page.locator("#btnDevInfoOk").click()
                expect(page.locator("#devInfoModal")).to_be_hidden()
                web_app_src = page.evaluate("() => fetch('/app.js').then(r => r.text())")
                assert "e.target.closest('.brand-logo, .welcome-logo')" in web_app_src and 'class="welcome-logo"' in web_app_src, "欢迎页绿底 AI 图标双击事件或模板缺失"
                print("PASS 开发者信息（v3.0.41）：双击管理端绿底 AI 图标弹出「开发者：一颗种子」「联系方式：fudanwuxi@126.com」两行文案，欢迎页绿底 AI 图标共用同一弹窗")
                # SSH 终端（v3.0.33 内嵌主区页签）：使用测试用假 ssh 客户端验证分组主机列表/右键菜单/设置/主机管理/密码弹窗/AI执行/粘贴/导出/日志
                expect(page.locator("#btnReport2")).to_have_count(0)
                expect(page.locator("#btnRemoteDesktop")).to_have_count(0)
                page.locator("#tabSsh").click()
                expect(page.locator("#panelSsh")).to_be_visible()
                expect(page.locator("#tabSsh")).to_have_class(re.compile(r"\bactive\b"))
                expect(page.locator("#panelChat")).to_be_hidden()
                expect(page.locator("#panelCmd")).to_be_hidden()
                expect(page.locator("#sshHostTree")).to_contain_text("还没有主机", timeout=15000)
                assert page.locator("#sshLines .ssh-empty").count() == 0, "SSH 终端空状态仍显示提示文字"
                assert page.locator("#sshLines").inner_text().strip() == "", "SSH 终端空状态应保持空白"
                expect(page.locator(".ssh-side-tip")).to_have_count(0)
                assert "右键空白处：添加主机 / 新建分组" not in page.locator("#panelSsh").inner_text(), "SSH 终端底部/左侧提示应已移除"
                expect(page.locator("#btnSshAiRun")).to_have_text("AI执行")
                expect(page.locator("#btnSshAiRun")).to_be_disabled()
                expect(page.locator("#sshCmdInput")).to_have_count(0)
                expect(page.locator("#sshConnPick")).to_have_count(0)
                expect(page.locator("#btnSshConnect")).to_have_count(0)
                expect(page.locator("#btnSshExport")).to_be_visible()
                expect(page.locator("#btnSshUpload")).to_be_visible()
                expect(page.locator("#btnSshDownload")).to_be_visible()
                expect(page.locator("#btnSshUpload")).to_be_disabled()
                expect(page.locator("#btnSshDownload")).to_be_disabled()
                expect(page.locator("#sshUploadInput")).to_have_count(1)
                # v3.0.50：工具栏移除「清屏」「重连」「断开」按钮（清屏保留在终端右键菜单）
                expect(page.locator("#btnSshClear")).to_have_count(0)
                expect(page.locator("#btnSshReconnect")).to_have_count(0)
                expect(page.locator("#btnSshDisconnect")).to_have_count(0)
                expect(page.locator("#btnSshSettings")).to_be_visible()
                expect(page.locator("#btnSshHosts")).to_be_visible()
                expect(page.locator("#sshAiInput")).to_be_visible()
                assert page.locator("#sshAiInput").get_attribute("placeholder") is None, "v3.0.36：AI执行输入框不应再有 placeholder 提示占位文字"
                assert page.locator("#sshAiInput").get_attribute("aria-label") == "AI 执行任务输入"
                expect(page.locator(".ssh-head-title")).to_have_count(0)
                expect(page.locator(".ssh-side-head")).to_have_count(0)
                expect(page.locator("#sshStatus")).to_have_text("未连接")
                assert page.evaluate("""() => {
                    const el = document.getElementById('sshScreen');
                    const cs = getComputedStyle(el);
                    return cs.overflowY === 'scroll' && cs.userSelect === 'text';
                }"""), "ssh screen scroll/select css"
                assert page.evaluate("""() => {
                    const panel = document.getElementById('panelSsh');
                    const ws = document.getElementById('sshWorkspace');
                    const cs = getComputedStyle(ws);
                    const tree = getComputedStyle(document.getElementById('sshHostTree'));
                    const pr = panel.getBoundingClientRect();
                    const wr = ws.getBoundingClientRect();
                    return cs.overflow === 'hidden' && cs.position === 'relative' && tree.overflowY === 'auto'
                        && ws.contains(document.getElementById('sshTermMenu')) && ws.contains(document.getElementById('sshPwdModal'))
                        && document.querySelector('.ssh-modal') === null && document.getElementById('btnCloseSsh') === null
                        && wr.width >= pr.width - 40 && wr.height >= pr.height - 40 && wr.width > 600 && wr.height > 380;
                }"""), "ssh embedded panel layout css"
                expect(page.locator("#btnSshAiExport")).to_have_text("导出 MD")
                expect(page.locator("#btnSshAiExport")).to_be_disabled()
                print("PASS Web SSH v3.0.33 界面：内嵌主界面页签（非独立弹窗），左侧分组主机列表/右键提示/主机管理/设置/导出/「AI执行」/「导出 MD」/旧表单已移除/自适应主区")

                # 设置弹窗（v3.0.33 精简）：删除右侧全部说明文字，单列表单 + 字号即时应用
                page.locator("#btnSshSettings").click()
                expect(page.locator("#sshSettingsModal")).to_be_visible()
                expect(page.locator("#sshSetFontSize")).to_be_visible()
                expect(page.locator("#sshSetAiRounds")).to_be_visible()
                assert page.locator("#sshSettingsHelp").count() == 0 and page.locator("#sshSettingsLocalInfo").count() == 0, "SSH 设置弹窗仍保留右侧说明"
                settings_geo = page.evaluate("""() => {
                    const card = document.querySelector('#sshSettingsModal .ssh-settings-modal');
                    const body = getComputedStyle(document.querySelector('#sshSettingsModal .ssh-settings-body'));
                    const labels = Array.from(document.querySelectorAll('#sshSettingsModal .ssh-settings-form label')).map(l => l.textContent.trim());
                    const r = card.getBoundingClientRect();
                    return { w: Math.round(r.width), cols: body.gridTemplateColumns.split(' ').length, labels: labels,
                             help: !!document.getElementById('sshSettingsHelp'), local: !!document.getElementById('sshSettingsLocalInfo') };
                }""")
                assert settings_geo["w"] <= 560 and settings_geo["cols"] == 1 and settings_geo["help"] is False and settings_geo["local"] is False, settings_geo
                assert len(settings_geo["labels"]) == 6, settings_geo
                assert any("自动保存终端日志" in t for t in settings_geo["labels"]) and any("允许模型在 SSH 会话中执行命令" in t for t in settings_geo["labels"]), settings_geo
                assert not any("OpenSSH" in t or "%USERPROFILE%" in t or "主机IP-时间戳" in t for t in settings_geo["labels"]), settings_geo
                page.locator("#sshSetFontSize").fill("16")
                page.locator("#sshSetAiRounds").fill("8")
                page.locator("#btnSaveSshSettings").click()
                expect(page.locator("#sshSettingsModal")).to_be_hidden(timeout=10000)
                assert wait_for(lambda: api(page, "/api/ssh/settings")["settings"].get("font_size") == 16
                                and api(page, "/api/ssh/settings")["settings"].get("ai_max_rounds") == 8, 10)
                expect(page.locator("#sshScreen")).to_have_css("font-size", "16px")
                assert page.evaluate("() => getComputedStyle(document.getElementById('sshScreen')).getPropertyValue('--ssh-line-height').trim()") == "21px"
                print("PASS Web SSH 设置弹窗 v3.0.33：删除右侧说明精简为单列表单（540px 单列），字号 16 与行高 21px 即时应用到终端")

                # 主机管理：新增预设主机（名称/分组/备注），选中后补充日志目录与自动保存日志；左侧主机树按分组显示
                ssh_log_dir = root / "webview2-ssh-logs"
                page.locator("#btnSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_visible()
                expect(page.locator("#sshHostsList")).to_contain_text("还没有预设主机")
                page.locator("#btnSshHostNew").click()
                page.locator("#sshHostName").fill("Web预设主机")
                page.locator("#sshHostGroup").fill("机房B")
                page.locator("#sshHostPort").fill("22")
                page.locator("#sshHostAddr").fill("127.0.0.1")
                page.locator("#sshHostUser").fill("demo")
                page.locator("#sshHostNote").fill("Web 备注")
                page.locator("#btnSshHostSave").click()
                expect(page.locator("#toast")).to_contain_text("主机已保存", timeout=10000)
                expect(page.locator("#sshHostsList .ssh-host-item")).to_have_count(1)
                expect(page.locator("#sshHostsList")).to_contain_text("机房B")
                page.locator("#sshHostsList .ssh-host-item .ssh-host-main").click()
                expect(page.locator("#sshHostName")).to_have_value("Web预设主机")
                page.locator("#sshHostLogDir").fill(str(ssh_log_dir))
                page.locator("#sshHostSaveLog").check()
                page.locator("#btnSshHostSave").click()
                expect(page.locator("#toast")).to_contain_text("主机已保存", timeout=10000)
                assert wait_for(lambda: any(c.get("host") == "127.0.0.1" and c.get("name") == "Web预设主机" and c.get("group") == "机房B"
                                            and c.get("note") == "Web 备注" and c.get("save_log") is True
                                            and c.get("log_dir") == str(ssh_log_dir) for c in api(page, "/api/ssh/status")["saved"]), 10), api(page, "/api/ssh/status")["saved"]
                host_saved = api(page, "/api/ssh/status")["saved"]
                assert all("password" not in c and "passphrase" not in c
                           and c.get("auth") in ("password", "key", "agent") for c in host_saved), host_saved
                page.locator("#btnCloseSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_hidden()
                expect(page.locator("#sshHostTree")).to_contain_text("机房B")
                expect(page.locator("#sshHostTree")).to_contain_text("Web预设主机")
                expect(page.locator("#sshHostTree")).to_contain_text("127.0.0.1")
                print("PASS Web SSH 主机管理：保存预设主机（名称/分组/备注/日志选项），左侧主机树按分组显示，不保存密码")

                # 左侧主机列表点击主机 → 密码弹窗（不保存）→ 直接连接；主机不保存密码
                page.locator('#sshHostTree [data-node^="saved:"]').click()
                expect(page.locator("#sshPwdModal")).to_be_visible(timeout=8000)
                expect(page.locator("#sshPwdTitle")).to_contain_text("Web预设主机")
                expect(page.locator("#sshPwdSub")).to_contain_text("密码仅本次连接使用，不保存")
                page.locator("#sshPwdInput").fill("demo-pass")
                page.locator("#btnSshPwdOk").click()
                expect(page.locator("#sshPwdModal")).to_be_hidden()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=25000)
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.1", timeout=15000)
                expect(page.locator("#sshLines")).to_contain_text("fake$")
                expect(page.locator("#sshStatus")).to_contain_text("正在记录日志", timeout=10000)
                expect(page.locator("#sshStatus")).to_contain_text(str(ssh_log_dir))
                expect(page.locator("#btnSshAiRun")).to_be_enabled()
                assert wait_for(lambda: any(c.get("last_used_at") for c in api(page, "/api/ssh/status")["saved"]), 10)
                assert page.evaluate("() => document.getElementById('sshPassword').value") == ""
                conn_text = (data / "ssh_connections.json").read_text(encoding="utf-8")
                assert '"password":' not in conn_text and '"passphrase":' not in conn_text and "demo-pass" not in conn_text
                print("PASS Web SSH 主机列表点击直连：密码弹窗（不保存）、日志路径状态栏提示、主机最近使用时间更新")
                # v3.0.50：主机管理保存密码（本机加密落盘、表单掩码与回填），点击主机/主机管理「连接」直接连接不再弹窗
                page.locator("#btnSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_visible()
                expect(page.locator("#sshHostsList .ssh-host-item")).to_have_count(1)
                expect(page.locator("#sshHostPasswordField")).to_be_visible()
                expect(page.locator("#sshHostPassword")).to_have_attribute("type", "password")
                page.locator("#sshHostPassword").fill("demo-pass")
                page.locator("#btnSshHostSave").click()
                expect(page.locator("#toast")).to_contain_text("密码已加密保存", timeout=10000)
                conn_text_pw = (data / "ssh_connections.json").read_text(encoding="utf-8")
                assert '"password":' in conn_text_pw and "demo-pass" not in conn_text_pw and '"passphrase":' not in conn_text_pw, "密码应加密落盘且不含明文"
                assert api(page, "/api/ssh/status")["saved"][0].get("password") == "demo-pass"
                expect(page.locator("#sshHostPassword")).to_have_value("demo-pass")
                page.locator("#sshHostAuth").select_option("key")
                expect(page.locator("#sshHostPasswordField")).to_have_class(re.compile(r"\bhidden\b"))
                page.locator("#sshHostAuth").select_option("password")
                expect(page.locator("#sshHostPasswordField")).to_be_visible()
                expect(page.locator("#sshHostPassword")).to_have_value("demo-pass")
                page.locator("#btnCloseSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_hidden()
                # 先退出当前会话（工具栏已无「断开」按钮），再点击左侧主机：无密码弹窗直接连接
                page.locator("#sshScreen").click()
                page.keyboard.type("exit")
                page.keyboard.press("Enter")
                expect(page.locator("#sshStatus")).to_contain_text("连接已断开", timeout=15000)
                page.locator('#sshHostTree [data-node^="saved:"]').click()
                expect(page.locator("#sshPwdModal")).to_be_hidden()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=25000)
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.1", timeout=15000)
                assert page.evaluate("() => document.getElementById('sshPassword').value") == ""
                # 主机管理「连接」按钮同样不再弹密码窗（已有会话先静默断开再直连）
                page.locator("#btnSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_visible()
                page.locator('#sshHostsList [data-host-act="connect"]').click()
                expect(page.locator("#sshHostsModal")).to_be_hidden()
                expect(page.locator("#sshPwdModal")).to_be_hidden()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=25000)
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.1", timeout=15000)
                assert page.evaluate("() => document.getElementById('sshPassword').value") == ""
                print("PASS Web SSH 主机保存密码（v3.0.50）：密码框掩码/仅密码认证显示、加密落盘无明文、编辑回填，点击主机与主机管理「连接」直接连接不再弹窗")
                # v3.0.33 页签切换保留 SSH 会话与终端画面
                page.locator('#mainTabs [data-tab="chat"]').click()
                expect(page.locator("#panelChat")).to_be_visible()
                expect(page.locator("#panelSsh")).to_be_hidden()
                page.locator('#mainTabs [data-tab="ssh"]').click()
                expect(page.locator("#panelSsh")).to_be_visible()
                expect(page.locator("#sshStatus")).to_contain_text("已连接")
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.1")
                expect(page.locator("#sshStatus")).to_contain_text("正在记录日志")
                print("PASS Web SSH 页签切换保留会话：切到「对话排查」再切回「SSH 终端」仍保持已连接与终端画面")

                # v3.0.35 主机栏图标按钮收起/展开：紧凑「☰」按钮，收起后隐藏左侧主机栏并自动重算列宽
                expect(page.locator("#btnSshToggleSide")).to_have_text("☰")
                expect(page.locator("#btnSshToggleSide")).to_have_attribute("aria-label", "收起左侧主机栏")
                toggle_w = page.evaluate("() => Math.round(document.getElementById('btnSshToggleSide').getBoundingClientRect().width)")
                assert toggle_w <= 34, toggle_w
                side_w_before = page.evaluate("() => Math.round(document.querySelector('.ssh-main').getBoundingClientRect().width)")
                page.locator("#btnSshToggleSide").click()
                expect(page.locator("#sshWorkspace")).to_have_class(re.compile(r"\bssh-side-collapsed\b"))
                expect(page.locator("#btnSshToggleSide")).to_have_text("☰")
                expect(page.locator("#btnSshToggleSide")).to_have_attribute("aria-label", "展开左侧主机栏")
                expect(page.locator("#btnSshToggleSide")).to_have_class(re.compile(r"\bactive\b"))
                expect(page.locator(".ssh-side")).to_be_hidden()
                assert page.evaluate("() => document.getElementById('btnSshToggleSide').getAttribute('aria-expanded')") == "false"
                side_geo = page.evaluate("() => { const main = document.querySelector('.ssh-main').getBoundingClientRect(); const side = document.querySelector('.ssh-side'); const panel = document.getElementById('panelSsh').getBoundingClientRect(); return { mainW: Math.round(main.width), sideW: Math.round(side.getBoundingClientRect().width), panelW: Math.round(panel.width), inPanel: main.width >= panel.width - 60 }; }")
                assert side_geo["sideW"] == 0 and side_geo["mainW"] > side_w_before and side_geo["inPanel"], side_geo
                page.locator("#btnSshToggleSide").click()
                expect(page.locator("#sshWorkspace")).not_to_have_class(re.compile(r"\bssh-side-collapsed\b"))
                expect(page.locator("#btnSshToggleSide")).to_have_attribute("aria-label", "收起左侧主机栏")
                expect(page.locator("#btnSshToggleSide")).not_to_have_class(re.compile(r"\bactive\b"))
                expect(page.locator(".ssh-side")).to_be_visible()
                assert page.evaluate("() => document.getElementById('btnSshToggleSide').getAttribute('aria-expanded')") == "true"
                print("PASS Web SSH 主机栏图标按钮收起/展开：紧凑「☰」按钮，收起隐藏左侧主机栏，终端区域变宽占满主区，展开后恢复")

                page.locator("#sshScreen").click()
                page.keyboard.insert_text("hello 中文")
                page.keyboard.press("Enter")
                expect(page.locator("#sshLines")).to_contain_text("GOT:hello 中文", timeout=15000)
                page.locator("#sshScreen").click()
                page.keyboard.type("keytest")
                page.keyboard.press("Enter")
                expect(page.locator("#sshLines")).to_contain_text("GOT:keytest", timeout=15000)
                print("PASS Web SSH 终端键盘输入（含中文）与命令回显")

                # 鼠标拖动选中文本 + Ctrl+C（不重建相同 HTML，保留选区）
                page.wait_for_timeout(300)
                line_loc = page.locator("#sshLines .ssh-line").filter(has_text="GOT:hello 中文").first
                line_box = line_loc.bounding_box()
                assert line_box and line_box["width"] > 60 and line_box["height"] > 8, line_box
                _ly = line_box["y"] + line_box["height"] / 2
                page.mouse.move(line_box["x"] + 6, _ly)
                page.mouse.down()
                page.mouse.move(line_box["x"] + 120, _ly, steps=6)
                page.mouse.up()
                drag_sel = page.evaluate("() => window.getSelection().toString()")
                assert drag_sel.strip() and ("GOT" in drag_sel or "hello" in drag_sel), repr(drag_sel)
                page.keyboard.press("Control+c")
                still_sel = page.evaluate("() => window.getSelection().toString()")
                assert still_sel.strip() == drag_sel.strip(), (drag_sel, still_sel)
                # 终端右键菜单：复制选中 / 复制全部输出 / 粘贴 / 粘贴并回车 / 上传文件到主机… / 从主机下载文件… / 导出终端输出… / 清屏
                page.evaluate("""() => {
                    const el = document.getElementById('sshScreen');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 80, clientY: r.top + 60 }));
                }""")
                expect(page.locator("#sshTermMenu")).to_be_visible()
                term_labels = page.locator("#sshTermMenu button").all_inner_texts()
                assert term_labels == ["复制选中", "复制全部输出", "粘贴", "粘贴并回车", "上传文件到主机…", "从主机下载文件…", "导出终端输出…", "清屏"], term_labels
                assert page.locator("#sshTermMenu .ssh-ctx-ico").count() == 8, "终端右键菜单缺少线性图标"
                assert page.locator("#sshTermMenu button").nth(4).is_enabled(), "已连接时右键菜单「上传文件到主机…」应可用"
                assert page.locator("#sshTermMenu button").nth(5).is_enabled(), "已连接时右键菜单「从主机下载文件…」应可用"
                # v3.0.58 设计规范：菜单圆角统一使用 --radius-card（12px）
                assert page.locator("#sshTermMenu").evaluate("el => getComputedStyle(el).borderRadius") in ("12px", "13px"), "终端右键菜单未应用圆角卡片样式"
                assert page.locator("#sshTermMenu button").nth(0).is_enabled(), "右键菜单「复制选中」在存在选区时应可用"
                page.keyboard.press("Escape")
                expect(page.locator("#sshTermMenu")).to_be_hidden()
                print("PASS Web SSH 鼠标拖选复制：拖动选中终端文本并 Ctrl+C（选区保留）+ 终端右键菜单项完整")

                # 右键「粘贴并回车」（在当前页面模拟剪贴板 readText）与 paste 事件（Ctrl+V 路径）
                page.evaluate("""() => {
                    const fake = { readText: () => Promise.resolve('paste-enter'), writeText: () => Promise.resolve() };
                    try { Object.defineProperty(navigator, 'clipboard', { value: fake, configurable: true }); } catch (e) {}
                    try { Object.defineProperty(Navigator.prototype, 'clipboard', { get: () => fake, configurable: true }); } catch (e) {}
                    window.getSelection().removeAllRanges();
                    const el = document.getElementById('sshScreen');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 90, clientY: r.top + 80 }));
                }""")
                expect(page.locator("#sshTermMenu")).to_be_visible()
                expect(page.locator("#panelSsh")).to_be_visible()
                page.locator("#sshTermMenu button", has_text="粘贴并回车").click()
                expect(page.locator("#sshLines")).to_contain_text("GOT:paste-enter", timeout=15000)
                page.locator("#sshScreen").click()
                page.evaluate("""() => {
                    const dt = new DataTransfer();
                    dt.setData('text/plain', 'paste-me');
                    document.getElementById('sshInput').dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt }));
                }""")
                page.keyboard.press("Enter")
                expect(page.locator("#sshLines")).to_contain_text("GOT:paste-me", timeout=15000)
                print("PASS Web SSH 粘贴：右键「粘贴并回车」与 paste 事件（Ctrl+V 路径）均送入终端执行")

                # 导出：拦截 a.click / URL.createObjectURL 捕获 Blob（文件名 ssh-主机-时间戳.txt，UTF-8 BOM + CRLF；不弹原生保存框）
                export_info = page.evaluate("""async () => {
                    const origClick = HTMLAnchorElement.prototype.click;
                    const origCreate = URL.createObjectURL;
                    const origRevoke = URL.revokeObjectURL;
                    let capturedName = '', capturedBlob = null;
                    HTMLAnchorElement.prototype.click = function () {
                        if (this.download) { capturedName = this.download; return; }
                        return origClick.apply(this, arguments);
                    };
                    URL.createObjectURL = function (obj) {
                        try { if (obj instanceof Blob) capturedBlob = obj; } catch (e) {}
                        return origCreate.call(URL, obj);
                    };
                    URL.revokeObjectURL = function () {};
                    try {
                        document.getElementById('btnSshExport').click();
                        await new Promise(r => setTimeout(r, 80));
                        if (!capturedBlob || !capturedName) return { ok: false };
                        const buf = await capturedBlob.arrayBuffer();
                        const bytes = Array.from(new Uint8Array(buf));
                        return { ok: true, name: capturedName, bom: bytes[0] === 239 && bytes[1] === 187 && bytes[2] === 191,
                                 size: bytes.length, text: new TextDecoder('utf-8').decode(buf) };
                    } finally {
                        HTMLAnchorElement.prototype.click = origClick;
                        URL.createObjectURL = origCreate;
                        URL.revokeObjectURL = origRevoke;
                    }
                }""")
                assert export_info.get("ok") and re.fullmatch(r"ssh-127\.0\.0\.1-\d{8}-\d{6}\.txt", export_info["name"]), export_info
                assert export_info.get("bom") and "\r\n" in export_info["text"] and "GOT:hello 中文" in export_info["text"], export_info
                assert "GOT:paste-enter" in export_info["text"] and "GOT:paste-me" in export_info["text"], export_info
                print("PASS Web SSH 导出：ssh-主机-时间戳.txt，UTF-8 BOM + CRLF，含全部终端输出")

                # AI 助手：当前配置模型（mock）通过 ssh_exec 在会话中执行命令，结果面板显示步骤/输出/最终回答；AI 内部标记不出现在终端
                page.locator("#sshAiInput").fill("查看一下是否有 rz 命令，如果没有，就帮我安装一下。")
                page.locator("#btnSshAiRun").click()
                expect(page.locator("#sshAiPanel")).to_be_visible(timeout=10000)
                expect(page.locator("#sshAiStatus")).to_contain_text("完成", timeout=60000)
                expect(page.locator("#sshAiLog .ai-user")).to_contain_text("查看一下是否有 rz 命令")
                expect(page.locator("#sshAiLog .ai-head.msg-head")).to_contain_text("Windows AI助手")
                expect(page.locator("#sshAiLog .ai-step .ai-step-head")).to_contain_text("步骤 1")
                expect(page.locator("#sshAiLog .ai-step .ai-badge-ok")).to_have_text("成功")
                expect(page.locator("#sshAiLog .ai-step pre.ai-cmd")).to_contain_text("$ echo ITEXE-AI-OK")
                expect(page.locator("#sshAiLog .ai-step pre.ai-out")).to_contain_text("ITEXE-AI-OK")
                expect(page.locator("#sshAiLog .ai-answer .ai-role")).to_have_count(0)
                expect(page.locator("#sshAiLog .ai-answer .ai-md")).to_contain_text("已完成：命令输出 ITEXE-AI-OK")
                expect(page.locator("#sshAiLog .ai-answer .ai-md p")).to_have_count(1)
                expect(page.locator("#sshLines")).to_contain_text("ITEXE-AI-OK")
                page_lines = page.locator("#sshLines").inner_text()
                assert "__EB" not in page_lines and "__EE" not in page_lines, "AI 内部起止标记不应出现在终端画面"
                expect(page.locator("#btnSshAiRun")).to_be_enabled()
                expect(page.locator("#btnSshAiExport")).to_be_enabled()
                print("PASS Web SSH AI执行：模型调用 ssh_exec 在当前会话执行 echo ITEXE-AI-OK，结果面板显示步骤/回答，内部标记不显示在终端")
                # v3.0.33 AI 执行结果导出 Markdown（默认 .md；UTF-8 BOM + CRLF；结构含任务/主机/步骤/AI 回答）
                ai_export = page.evaluate("""async () => {
                    const origClick = HTMLAnchorElement.prototype.click;
                    const origCreate = URL.createObjectURL;
                    const origRevoke = URL.revokeObjectURL;
                    let capturedName = '', capturedBlob = null;
                    HTMLAnchorElement.prototype.click = function () {
                        if (this.download) { capturedName = this.download; return; }
                        return origClick.apply(this, arguments);
                    };
                    URL.createObjectURL = function (obj) {
                        try { if (obj instanceof Blob) capturedBlob = obj; } catch (e) {}
                        return origCreate.call(URL, obj);
                    };
                    URL.revokeObjectURL = function () {};
                    try {
                        document.getElementById('btnSshAiExport').click();
                        await new Promise(r => setTimeout(r, 80));
                        if (!capturedBlob || !capturedName) return { ok: false };
                        const buf = await capturedBlob.arrayBuffer();
                        const bytes = Array.from(new Uint8Array(buf));
                        return { ok: true, name: capturedName, bom: bytes[0] === 239 && bytes[1] === 187 && bytes[2] === 191,
                                 size: bytes.length, text: new TextDecoder('utf-8').decode(buf) };
                    } finally {
                        HTMLAnchorElement.prototype.click = origClick;
                        URL.createObjectURL = origCreate;
                        URL.revokeObjectURL = origRevoke;
                    }
                }""")
                assert ai_export.get("ok") and re.fullmatch(r"AI执行结果-(?:demo_)?127\.0\.0\.1-\d{8}-\d{6}\.md", ai_export["name"]), ai_export
                ai_md_text = ai_export.get("text", "")
                assert ai_export.get("bom") and "\r\n" in ai_md_text and "\n" not in ai_md_text.replace("\r\n", ""), ai_md_text[:300]
                assert "# SSH AI 执行结果" in ai_md_text and "- 任务：查看一下是否有 rz 命令" in ai_md_text, ai_md_text[:300]
                assert "- 主机：" in ai_md_text and "127.0.0.1" in ai_md_text and "- 状态：完成" in ai_md_text, ai_md_text[:300]
                assert "## 步骤 1 · 成功" in ai_md_text and "```powershell" in ai_md_text and "$ echo ITEXE-AI-OK" in ai_md_text, ai_md_text[:600]
                assert "```text" in ai_md_text and "ITEXE-AI-OK" in ai_md_text and "## AI 回答" in ai_md_text, ai_md_text[:900]
                assert "已完成：命令输出 ITEXE-AI-OK" in ai_md_text, ai_md_text[-400:]
                print("PASS Web SSH AI 执行结果导出 Markdown：AI执行结果-主机-时间戳.md，UTF-8 BOM + CRLF，含任务/主机/步骤命令与输出/AI 回答")

                # v3.0.55 样式（参考 AI 诊断）：助手头部 / 右对齐浅绿任务气泡 / 步骤徽标胶囊 + 浅灰代码块 / 回答透明直接排版 / 思考过程透明
                ai_cards = page.evaluate("() => { const cs = el => getComputedStyle(el); const step = document.querySelector('#sshAiLog .ai-step'); const ans = document.querySelector('#sshAiLog .ai-answer'); const user = document.querySelector('#sshAiLog .ai-user'); const bubble = document.querySelector('#sshAiLog .ai-user-text'); const head = document.querySelector('#sshAiLog .ai-step .ai-step-head'); const cmd = step ? step.querySelector('pre.ai-cmd') : null; return { stepRadius: cs(step).borderRadius, stepBg: cs(step).backgroundColor, stepBorderLeft: cs(step).borderLeftWidth, stepShadow: cs(step).boxShadow, stepHeadRadius: head ? cs(head).borderRadius : '', ansRadius: cs(ans).borderRadius, ansBg: cs(ans).backgroundColor, ansShadow: cs(ans).boxShadow, userBg: cs(user).backgroundColor, bubbleBg: bubble ? cs(bubble).backgroundColor : '', bubbleRadius: bubble ? cs(bubble).borderRadius : '', cmdBg: cmd ? cs(cmd).backgroundColor : '', gap: cs(document.getElementById('sshAiLog')).rowGap }; }")
                assert ai_cards["ansBg"] == "rgba(0, 0, 0, 0)" and ai_cards["ansRadius"] == "0px" and ai_cards["ansShadow"] == "none", ai_cards
                assert ai_cards["stepBg"] == "rgba(0, 0, 0, 0)" and ai_cards["stepRadius"] == "0px" and ai_cards["stepShadow"] == "none", ai_cards
                assert ai_cards["stepBorderLeft"] == "0px" and ai_cards["stepHeadRadius"] == "999px", ai_cards
                assert ai_cards["userBg"] == "rgba(0, 0, 0, 0)" and ai_cards["bubbleBg"] == "rgb(239, 246, 242)" and ai_cards["bubbleRadius"].startswith("14px"), ai_cards
                assert ai_cards["cmdBg"] == "rgb(246, 248, 247)", ai_cards

                mock_step = {"tool": "ssh_exec", "command": "echo MOCK-STEP", "ok": True, "output": "MOCK-STEP",
                             "error": "", "duration_ms": 120, "timed_out": False, "blocked": False}
                mock_events = [
                    {"type": "reasoning", "text": "先检查 rz 是否已安装。"},
                    {"type": "delta", "text": "我先执行命令确认。"},
                    {"type": "answer_reset"},
                    {"type": "step_start", "index": 1, "tool": "ssh_exec", "command": "echo MOCK-STEP"},
                    {"type": "step_output", "index": 1, "output": "MOCK-"},
                    {"type": "step", "index": 1, "step": mock_step},
                    {"type": "reasoning", "text": "命令执行成功，整理结果。"},
                    {"type": "delta", "text": "**流式回答**：MOCK-STEP 已执行。\n\n- 结果正常"},
                    {"type": "done", "result": {"ok": True, "answer": "**流式回答**：MOCK-STEP 已执行。\n\n- 结果正常",
                                                 "steps": [mock_step], "rounds": 1, "cancelled": False, "error": "",
                                                 "session_id": "mock", "request_id": "mock-sse-1",
                                                 "reasoning": "先检查 rz 是否已安装。命令执行成功，整理结果。"}},
                ]
                mock_sse_body = "".join("event: %s\ndata: %s\n\n" % (ev["type"], json.dumps(ev, ensure_ascii=False)) for ev in mock_events)

                def _mock_ai_stream(route):
                    route.fulfill(status=200, headers={"Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache"}, body=mock_sse_body)

                page.route("**/api/ssh/ai/stream", _mock_ai_stream)
                try:
                    page.locator("#sshAiInput").fill("流式卡片回归")
                    page.locator("#btnSshAiRun").click()
                    expect(page.locator("#sshAiStatus")).to_contain_text("完成（1 步）", timeout=15000)
                    expect(page.locator("#sshAiLog .ai-user")).to_contain_text("流式卡片回归")
                    expect(page.locator("#sshAiLog .ai-reason")).to_have_count(1)
                    expect(page.locator("#sshAiLog .ai-reason")).not_to_have_class(re.compile(r"\bopen\b"))
                    expect(page.locator("#sshAiLog .ai-reason .ai-reason-head")).to_contain_text("思考过程")
                    expect(page.locator("#sshAiLog .ai-reason .ai-reason-head")).to_contain_text("（展开）")
                    page.locator("#sshAiLog .ai-reason .ai-reason-head").click()
                    expect(page.locator("#sshAiLog .ai-reason")).to_have_class(re.compile(r"\bopen\b"))
                    expect(page.locator("#sshAiLog .ai-reason .ai-reason-body")).to_contain_text("先检查 rz 是否已安装。")
                    expect(page.locator("#sshAiLog .ai-reason .ai-reason-body")).to_contain_text("命令执行成功，整理结果。")
                    expect(page.locator("#sshAiLog .ai-reason .ai-reason-head")).to_contain_text("（收起）")
                    expect(page.locator("#sshAiLog .ai-preamble")).to_contain_text("我先执行命令确认。")
                    expect(page.locator("#sshAiLog .ai-step .ai-step-head")).to_contain_text("步骤 1")
                    expect(page.locator("#sshAiLog .ai-step .ai-badge-ok")).to_have_text("成功")
                    expect(page.locator("#sshAiLog .ai-step pre.ai-cmd")).to_contain_text("$ echo MOCK-STEP")
                    expect(page.locator("#sshAiLog .ai-step pre.ai-out")).to_contain_text("MOCK-STEP")
                    expect(page.locator("#sshAiLog .ai-head.msg-head")).to_contain_text("Windows AI助手")
                    expect(page.locator("#sshAiLog .ai-answer .ai-role")).to_have_count(0)
                    expect(page.locator("#sshAiLog .ai-answer .ai-md")).to_contain_text("流式回答：MOCK-STEP 已执行。")
                    expect(page.locator("#sshAiLog .ai-answer .ai-md strong")).to_contain_text("流式回答")
                    expect(page.locator("#sshAiLog .ai-answer .ai-md li")).to_contain_text("结果正常")
                    expect(page.locator("#btnSshAiRun")).to_be_enabled()
                    expect(page.locator("#btnSshAiExport")).to_be_enabled()
                    print("PASS Web SSH AI 流式 + 卡片（v3.0.34）：SSE reasoning/delta/answer_reset/step_start/step_output/step/done，渲染可折叠思考卡/过程说明卡/步骤卡/回答 Markdown 卡")
                finally:
                    page.unroute("**/api/ssh/ai/stream")

                # v3.0.50：工具栏已移除「断开」按钮，在终端输入 exit 退出会话（会话结束自动断开并保存日志）
                page.locator("#sshScreen").click()
                page.keyboard.type("exit")
                page.keyboard.press("Enter")
                expect(page.locator("#sshStatus")).to_contain_text("已断开", timeout=15000)
                expect(page.locator("#sshStatus")).to_contain_text("日志已保存", timeout=10000)
                assert wait_for(lambda: "已保存终端日志" in (page.locator("#sshLogHint").text_content() or "") and str(ssh_log_dir) in (page.locator("#sshLogHint").text_content() or ""), 10)
                # v3.0.50：本轮新增保存密码直连 / 主机管理连接等会话（各自生成日志），按当前会话日志提示中的路径取日志文件
                _log_hint_text = page.locator("#sshLogHint").text_content() or ""
                _log_match = re.search(r"已保存终端日志：(.+?\.log)", _log_hint_text)
                assert _log_match, _log_hint_text
                web_log = Path(_log_match.group(1))
                assert web_log.is_file() and web_log.parent == ssh_log_dir, web_log
                assert re.fullmatch(r"127\.0\.0\.1-\d{8}-\d{6}(?:-\d+)?\.log", web_log.name), web_log.name
                assert wait_for(lambda: "GOT:keytest" in web_log.read_text(encoding="utf-8-sig", errors="replace"), 10)
                web_log_raw = web_log.read_bytes()
                assert web_log_raw[:3] == b"\xef\xbb\xbf" and b"\r\n" in web_log_raw, "log BOM+CRLF"
                web_log_text = web_log_raw.decode("utf-8-sig", errors="replace")
                assert "Connected to demo@127.0.0.1" in web_log_text and "GOT:hello 中文" in web_log_text and "ITEXE-AI-OK" in web_log_text, web_log_text[-300:]
                assert "demo-pass" not in web_log_text and "__EB" not in web_log_text and "__EE" not in web_log_text, "密码/内部标记不应写入终端日志"
                print("PASS Web SSH 自动保存日志：主机IP-时间戳.log、UTF-8 BOM + CRLF、正在记录/已保存路径提示、无密码/内部标记")

                # 主机管理「连接」按钮：关闭主机管理 → 密码弹窗 → 直接连接（已有会话先静默断开）
                page.locator("#btnSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_visible()
                expect(page.locator("#sshHostsList .ssh-host-item")).to_have_count(1)
                # v3.0.50：先清空已保存密码，验证未保存密码主机的密码弹窗流程仍正常
                page.locator("#sshHostPassword").fill("")
                page.locator("#btnSshHostSave").click()
                expect(page.locator("#toast")).to_contain_text("主机已保存", timeout=10000)
                assert wait_for(lambda: all("password" not in c for c in api(page, "/api/ssh/status")["saved"]), 10), api(page, "/api/ssh/status")["saved"]
                expect(page.locator("#sshHostPassword")).to_have_value("")
                page.locator('#sshHostsList [data-host-act="connect"]').click()
                expect(page.locator("#sshHostsModal")).to_be_hidden()
                expect(page.locator("#sshPwdModal")).to_be_visible(timeout=8000)
                page.locator("#sshPwdInput").fill("demo-pass")
                page.locator("#btnSshPwdOk").click()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=25000)
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.1", timeout=15000)
                page.locator("#sshScreen").click()
                page.keyboard.type("exit")
                page.keyboard.press("Enter")
                expect(page.locator("#sshStatus")).to_contain_text("已断开", timeout=15000)
                # 主机树点击：密码弹窗取消不连接；右键主机「连接」再次弹窗并直接连接
                page.locator('#sshHostTree [data-node^="saved:"]').click()
                expect(page.locator("#sshPwdModal")).to_be_visible(timeout=8000)
                page.locator("#btnSshPwdCancel").click()
                expect(page.locator("#sshPwdModal")).to_be_hidden()
                expect(page.locator("#sshStatus")).to_contain_text("已取消连接")
                expect(page.locator("#btnSshUpload")).to_be_disabled()
                expect(page.locator("#btnSshDownload")).to_be_disabled()
                page.evaluate("""() => {
                    const el = document.querySelector('#sshHostTree [data-node^="saved:"]');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 20, clientY: r.top + 10 }));
                }""")
                expect(page.locator("#sshHostMenu")).to_be_visible()
                host_labels = page.locator("#sshHostMenu button").all_inner_texts()
                assert host_labels == ["连接", "编辑主机", "删除主机"], host_labels
                page.locator("#sshHostMenu button", has_text="连接").click()
                expect(page.locator("#sshPwdModal")).to_be_visible(timeout=8000)
                page.locator("#sshPwdInput").fill("demo-pass")
                page.locator("#btnSshPwdOk").click()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=25000)
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.1", timeout=15000)
                page.locator("#sshScreen").click()
                page.keyboard.type("exit")
                page.keyboard.press("Enter")
                expect(page.locator("#sshStatus")).to_contain_text("已断开", timeout=15000)
                print("PASS Web SSH 预设主机连接：主机管理「连接」、左侧主机点击、右键「连接」均弹出密码框并直接连接；取消不连接")

                # 左侧主机树右键：空白处（添加主机 / 新建分组）、分组（在此分组添加主机 / 重命名 / 删除）、主机（连接 / 编辑 / 删除）
                page.evaluate("""() => {
                    const box = document.getElementById('sshHostTree');
                    const r = box.getBoundingClientRect();
                    box.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 24, clientY: r.bottom - 10 }));
                }""")
                expect(page.locator("#sshHostMenu")).to_be_visible()
                blank_labels = page.locator("#sshHostMenu button").all_inner_texts()
                assert blank_labels == ["添加主机", "新建分组"], blank_labels
                menu_style = page.evaluate("""() => {
                    const m = document.getElementById('sshHostMenu');
                    const btns = Array.from(m.querySelectorAll('button'));
                    return {
                        radius: getComputedStyle(m).borderRadius,
                        icons: m.querySelectorAll('.ssh-ctx-ico').length,
                        labels: btns.map(b => (b.querySelector('.ssh-ctx-label') || {}).textContent || ''),
                        uses: btns.map(b => { const u = b.querySelector('use'); return u ? u.getAttribute('href') : ''; })
                    };
                }""")
                assert menu_style["radius"] in ("12px", "13px") and menu_style["icons"] == 2, menu_style
                assert menu_style["labels"] == ["添加主机", "新建分组"], menu_style
                assert menu_style["uses"] == ["#i-plus", "#i-folder-plus"], menu_style
                page.locator("#sshHostMenu button", has_text="新建分组").click()
                expect(page.locator("#sshTextModal")).to_be_visible()
                expect(page.locator("#sshTextTitle")).to_contain_text("新建 SSH 主机分组")
                page.locator("#sshTextInput").fill("机房A")
                page.locator("#btnSshTextOk").click()
                expect(page.locator("#sshTextModal")).to_be_hidden()
                expect(page.locator("#sshHostTree")).to_contain_text("机房A", timeout=10000)
                assert "机房A" in api(page, "/api/ssh/status")["host_groups"]

                # 分组右键「在此分组添加主机」预填分组
                page.evaluate("""() => {
                    const el = document.querySelector('#sshHostTree [data-toggle="grp:机房B"]');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 30, clientY: r.top + 10 }));
                }""")
                expect(page.locator("#sshHostMenu")).to_be_visible()
                group_labels = page.locator("#sshHostMenu button").all_inner_texts()
                assert group_labels == ["在此分组添加主机", "重命名分组", "删除分组"], group_labels
                assert page.locator("#sshHostMenu button.danger").count() == 1, "分组菜单「删除分组」应使用危险项样式"
                page.locator("#sshHostMenu button", has_text="在此分组添加主机").click()
                expect(page.locator("#sshHostsModal")).to_be_visible(timeout=10000)
                expect(page.locator("#sshHostGroup")).to_have_value("机房B")
                expect(page.locator("#sshHostName")).to_have_value("")
                page.locator("#btnCloseSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_hidden()

                # 重命名分组（同步更新组内主机分组）并测试折叠/展开
                page.evaluate("""() => {
                    const el = document.querySelector('#sshHostTree [data-toggle="grp:机房B"]');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 30, clientY: r.top + 10 }));
                }""")
                page.locator("#sshHostMenu button", has_text="重命名分组").click()
                expect(page.locator("#sshTextModal")).to_be_visible()
                expect(page.locator("#sshTextInput")).to_have_value("机房B")
                page.locator("#sshTextInput").fill("机房C")
                page.locator("#btnSshTextOk").click()
                expect(page.locator("#sshTextModal")).to_be_hidden()
                expect(page.locator("#sshHostTree")).to_contain_text("机房C", timeout=10000)
                status_after_rename = api(page, "/api/ssh/status")
                assert "机房C" in status_after_rename["host_groups"] and "机房B" not in status_after_rename["host_groups"], status_after_rename["host_groups"]
                assert any(c.get("id") and c.get("group") == "机房C" for c in status_after_rename["saved"]), status_after_rename["saved"]
                page.locator('#sshHostTree [data-toggle="grp:机房C"]').click()
                expect(page.locator("#sshHostTree .ssh-tree-host")).to_have_count(0)
                page.locator('#sshHostTree [data-toggle="grp:机房C"]').click()
                expect(page.locator("#sshHostTree .ssh-tree-host")).to_have_count(1)

                # 删除分组（保留主机并改为未分组）
                page.evaluate("""() => {
                    const el = document.querySelector('#sshHostTree [data-toggle="grp:机房C"]');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 30, clientY: r.top + 10 }));
                }""")
                page.locator("#sshHostMenu button", has_text="删除分组").click()
                expect(page.locator("#sshConfirmModal")).to_be_visible()
                expect(page.locator("#sshConfirmSub")).to_contain_text("不会删除主机记录")
                page.locator("#btnSshConfirmOk").click()
                expect(page.locator("#sshConfirmModal")).to_be_hidden()
                expect(page.locator("#sshHostTree")).to_contain_text("未分组", timeout=10000)
                expect(page.locator("#sshHostTree .ssh-tree-host")).to_have_count(1)
                status_after_group_del = api(page, "/api/ssh/status")
                assert "机房C" not in status_after_group_del["host_groups"]
                assert any(c.get("name") == "Web预设主机" and c.get("group") == "" for c in status_after_group_del["saved"]), status_after_group_del["saved"]

                # v3.0.55：多主机独立 SSH 会话 / 切换只切视图不关闭旧会话 / 切换恢复画面 / AI 输出按主机隔离 / 删除主机只关闭该会话
                page.locator("#btnSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_visible()
                page.locator("#btnSshHostNew").click()
                page.locator("#sshHostName").fill("Web副主机")
                page.locator("#sshHostPort").fill("22")
                page.locator("#sshHostAddr").fill("127.0.0.2")
                page.locator("#sshHostUser").fill("demo")
                page.locator("#sshHostPassword").fill("demo-pass2")
                page.locator("#btnSshHostSave").click()
                expect(page.locator("#toast")).to_contain_text("主机已保存", timeout=10000)
                expect(page.locator("#sshHostsList .ssh-host-item")).to_have_count(2)
                page.locator("#btnCloseSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_hidden()
                expect(page.locator("#sshHostTree .ssh-tree-host")).to_have_count(2, timeout=10000)
                host_a = page.locator("#sshHostTree .ssh-tree-host", has_text="Web预设主机")
                host_b = page.locator("#sshHostTree .ssh-tree-host", has_text="Web副主机")
                host_a.click()
                expect(page.locator("#sshPwdModal")).to_be_visible(timeout=8000)
                page.locator("#sshPwdInput").fill("demo-pass")
                page.locator("#btnSshPwdOk").click()
                expect(page.locator("#sshPwdModal")).to_be_hidden()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=25000)
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.1", timeout=15000)
                page.locator("#sshScreen").click()
                page.keyboard.type("multi-a1")
                page.keyboard.press("Enter")
                expect(page.locator("#sshLines")).to_contain_text("GOT:multi-a1", timeout=15000)
                host_b.click()
                expect(page.locator("#sshPwdModal")).to_be_hidden()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=25000)
                expect(page.locator("#sshLines")).to_contain_text("Connected to demo@127.0.0.2", timeout=15000)
                assert "GOT:multi-a1" not in page.locator("#sshLines").inner_text(), "切换主机后终端仍显示上一台主机的画面"
                assert wait_for(lambda: len([s for s in api(page, "/api/ssh/status")["sessions"] if s.get("alive")]) == 2, 10), api(page, "/api/ssh/status")["sessions"]
                page.locator("#sshScreen").click()
                page.keyboard.type("multi-b1")
                page.keyboard.press("Enter")
                expect(page.locator("#sshLines")).to_contain_text("GOT:multi-b1", timeout=15000)
                host_a.click()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=10000)
                expect(page.locator("#sshLines")).to_contain_text("GOT:multi-a1", timeout=15000)
                assert "GOT:multi-b1" not in page.locator("#sshLines").inner_text(), "切回主机 A 后仍残留主机 B 的终端画面"
                page.locator("#sshScreen").click()
                page.keyboard.type("multi-a2")
                page.keyboard.press("Enter")
                expect(page.locator("#sshLines")).to_contain_text("GOT:multi-a2", timeout=15000)
                assert len([s for s in api(page, "/api/ssh/status")["sessions"] if s.get("alive")]) == 2, "切换主机不应关闭其他主机的 SSH 会话"
                print("PASS Web SSH 多主机独立会话（v3.0.55）：点击左侧主机只切换视图不关闭旧会话，各自输入/画面独立，切回恢复终端画面，后端保留 2 个存活会话")
                page.locator("#sshAiInput").fill("查看一下是否有 rz 命令，如果没有，就帮我安装一下。")
                page.locator("#btnSshAiRun").click()
                expect(page.locator("#sshAiPanel")).to_be_visible(timeout=10000)
                expect(page.locator("#sshAiStatus")).to_contain_text("完成", timeout=60000)
                expect(page.locator("#sshAiLog .ai-user")).to_contain_text("查看一下是否有 rz 命令")
                expect(page.locator("#btnSshAiExport")).to_be_enabled()
                host_b.click()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=10000)
                expect(page.locator("#sshAiPanel")).to_be_hidden(timeout=10000)
                expect(page.locator("#btnSshAiExport")).to_be_disabled()
                expect(page.locator("#sshAiLog .ai-user")).to_have_count(0)
                host_a.click()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=10000)
                expect(page.locator("#sshAiPanel")).to_be_visible(timeout=10000)
                expect(page.locator("#sshAiStatus")).to_contain_text("完成")
                expect(page.locator("#sshAiLog .ai-user")).to_contain_text("查看一下是否有 rz 命令")
                expect(page.locator("#sshAiLog .ai-head.msg-head")).to_contain_text("Windows AI助手")
                expect(page.locator("#btnSshAiExport")).to_be_enabled()
                print("PASS Web SSH AI 输出按主机隔离（v3.0.55）：切到主机 B 不显示主机 A 的 AI 结果且导出按钮禁用，切回主机 A 恢复 AI 面板/状态/结果与导出按钮")
                host_b.click()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=10000)
                host_b.click(button="right")
                expect(page.locator("#sshHostMenu")).to_be_visible()
                page.locator("#sshHostMenu button", has_text="删除主机").click()
                expect(page.locator("#sshConfirmModal")).to_be_visible()
                page.locator("#btnSshConfirmOk").click()
                expect(page.locator("#sshConfirmModal")).to_be_hidden()
                expect(page.locator("#sshHostTree .ssh-tree-host")).to_have_count(1, timeout=10000)
                assert wait_for(lambda: len([s for s in api(page, "/api/ssh/status")["sessions"] if s.get("alive")]) == 1, 10), api(page, "/api/ssh/status")["sessions"]
                page.locator("#sshHostTree .ssh-tree-host", has_text="Web预设主机").click()
                expect(page.locator("#sshStatus")).to_contain_text("已连接", timeout=10000)
                expect(page.locator("#sshLines")).to_contain_text("GOT:multi-a2", timeout=15000)
                print("PASS Web SSH 删除主机（v3.0.55）：只关闭被删除主机的 SSH 会话并清理状态，其他主机 SSH 会话保持连接")

                # 主机右键「删除主机」→ 确认弹窗 → 列表刷新；删除空分组后显示空提示；空白右键「添加主机」打开空表单
                page.evaluate("""() => {
                    const el = document.querySelector('#sshHostTree [data-node^="saved:"]');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 20, clientY: r.top + 10 }));
                }""")
                page.locator("#sshHostMenu button", has_text="删除主机").click()
                expect(page.locator("#sshConfirmModal")).to_be_visible()
                page.locator("#btnSshConfirmOk").click()
                expect(page.locator("#sshConfirmModal")).to_be_hidden()
                expect(page.locator("#sshHostTree .ssh-tree-host")).to_have_count(0, timeout=10000)
                assert api(page, "/api/ssh/status")["saved"] == []
                page.evaluate("""() => {
                    const el = document.querySelector('#sshHostTree [data-toggle="grp:机房A"]');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 30, clientY: r.top + 10 }));
                }""")
                page.locator("#sshHostMenu button", has_text="删除分组").click()
                expect(page.locator("#sshConfirmModal")).to_be_visible()
                page.locator("#btnSshConfirmOk").click()
                expect(page.locator("#sshConfirmModal")).to_be_hidden()
                expect(page.locator("#sshHostTree")).to_contain_text("还没有主机", timeout=10000)
                assert api(page, "/api/ssh/status")["host_groups"] == []
                page.evaluate("""() => {
                    const box = document.getElementById('sshHostTree');
                    const r = box.getBoundingClientRect();
                    box.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 24, clientY: r.bottom - 10 }));
                }""")
                page.locator("#sshHostMenu button", has_text="添加主机").click()
                expect(page.locator("#sshHostsModal")).to_be_visible(timeout=10000)
                expect(page.locator("#sshHostName")).to_have_value("")
                page.locator("#btnCloseSshHosts").click()
                expect(page.locator("#sshHostsModal")).to_be_hidden()
                print("PASS Web SSH 左侧主机列表右键菜单：空白/分组/主机项操作、分组重命名/删除同步主机、折叠展开、删除主机与添加主机")

                # v3.0.55：导出报告「当前会话」文件名 AI诊断_主机名_IP地址_年月日时分秒.md；当前设备 / 全部设备保持排障报告原名
                # WebView2 桌面模式由宿主 save-report 弹原生保存框（默认文件名在文末报告导出段断言），此处校验后端 /api/report/filename 与下载响应头
                status_for_name = api(page, "/api/status")

                def _name_part(value, fallback):
                    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', '_', str(value if value is not None else '').strip())
                    s = re.sub(r'\s+', '_', s)
                    s = re.sub(r'_+', '_', s).strip('._ ')[:60]
                    return s or fallback

                exp_prefix = ("AI诊断_" + _name_part(status_for_name.get("hostname"), "本机") + "_"
                              + _name_part(status_for_name.get("local_ip"), "IP") + "_")
                fn_session = api(page, "/api/report/filename?scope=session&device_id=local")["filename"]
                fn_current = api(page, "/api/report/filename?scope=current&device_id=local")["filename"]
                fn_all = api(page, "/api/report/filename?scope=all&device_id=local")["filename"]
                assert re.fullmatch(re.escape(exp_prefix) + r"\d{14}\.md", fn_session), (fn_session, exp_prefix)
                assert re.fullmatch(r"排障报告_当前设备_\d{8}_\d{4}\.md", fn_current), fn_current
                assert re.fullmatch(r"排障报告_全部设备_\d{8}_\d{4}\.md", fn_all), fn_all
                dl_headers = page.evaluate("""async () => {
                    const r = await fetch('/api/report?download=1&scope=session&device_id=local');
                    return { ok: r.ok, x: r.headers.get('X-Export-Filename') || '', cd: r.headers.get('Content-Disposition') || '' };
                }""")
                dl_x_name = urllib.parse.unquote(dl_headers["x"])
                assert dl_headers["ok"] and re.fullmatch(re.escape(exp_prefix) + r"\d{14}\.md", dl_x_name), (dl_headers, exp_prefix)
                assert "filename*=UTF-8''" in dl_headers["cd"] and re.search(r"\d{14}\.md", dl_headers["cd"]), dl_headers["cd"]
                print("PASS Web 导出报告文件名（v3.0.55）：当前会话 AI诊断_主机名_IP地址_年月日时分秒.md，当前设备 / 全部设备保持排障报告原名，下载响应头同步")

                # ---- v3.0.40 内嵌笔记（Web）：无默认根/新建按钮/格式下拉；右键新建；富文本（加粗/颜色/背景色/代码块/图片）保存与重新加载
                page.locator("#btnNotes").click()
                expect(page.locator("#panelNotes")).to_be_visible()
                expect(page.locator("#btnNotes")).to_have_class(re.compile(r"\bactive\b"))
                assert page.locator("#btnNotesNewFile").count() == 0 and page.locator("#btnNotesNewFolder").count() == 0, "笔记界面仍有新建按钮"
                assert page.locator("#notesExt").count() == 0, "笔记界面仍有格式下拉"
                assert page.locator("#btnNotesCopy, #btnNotesCut, #btnNotesPaste, #btnNotesSelectAll").count() == 0, "笔记界面仍有旧文本操作按钮"
                assert page.locator("#notesOutline, #notesOutlineSide, #notesQuickActions").count() == 0, "笔记界面仍残留大纲栏或第二行快捷操作"
                expect(page.locator("#btnNotesManage")).to_be_visible()
                expect(page.locator("#btnNotesManage")).to_have_text("管理 ▼")
                expect(page.locator("#btnNotesExport")).to_be_hidden()
                expect(page.locator("#btnNotesOpenDir")).to_be_hidden()
                for sel in ("#btnNotesSave", "#btnNotesBold", "#btnNotesCode", "#btnNotesSize", "#notesColor", "#notesBg", "#btnNotesManage"):
                    expect(page.locator(sel)).to_be_visible()
                page.locator("#btnNotesManage").click()
                expect(page.locator("#notesManageMenu")).to_be_visible()
                expect(page.locator("#btnNotesOpenDir")).to_have_text("打开笔记目录")
                assert page.locator("#notesManageMenu .notes-manage-item").all_inner_texts() == [
                    "导入 Markdown…", "导出 Markdown", "导出独立 HTML", "插入图片…", "编辑标签…", "按标签筛选",
                    "版本历史…", "回收站…", "备份全部笔记", "打开笔记目录"], page.locator("#notesManageMenu .notes-manage-item").all_inner_texts()
                page.locator("#btnNotesManage").click()
                expect(page.locator("#notesManageMenu")).to_be_hidden()
                tool_geo = page.evaluate("""() => {
                    const tools = document.getElementById('notesTools');
                    if (!tools) return null;
                    const items = Array.from(tools.children).filter(el => el.offsetParent !== null);
                    const rects = items.map(el => el.getBoundingClientRect());
                    const tops = Array.from(new Set(rects.map(r => Math.round(r.y))));
                    const tr = tools.getBoundingClientRect();
                    return { count: items.length, tops: tops, right: Math.max(...rects.map(r => r.right)), toolsRight: tr.right,
                             wrap: getComputedStyle(tools).flexWrap, texts: items.map(el => (el.textContent || '').trim()),
                             hasOldFmt: !!document.getElementById('notesFmt') };
                }""")
                assert tool_geo and tool_geo["count"] == 9 and max(tool_geo["tops"]) - min(tool_geo["tops"]) <= 8, tool_geo
                assert tool_geo["wrap"] == "nowrap" and tool_geo["right"] <= tool_geo["toolsRight"] + 1 and not tool_geo["hasOldFmt"], tool_geo
                for label_text in ("保存", "加粗", "代码块", "文字颜色", "背景色", "字号", "管理"):
                    assert any(label_text in t for t in tool_geo["texts"]), (label_text, tool_geo["texts"])
                expect(page.locator("#notesTree")).not_to_contain_text("我的笔记")
                notes_dir = data / "notes"
                assert notes_dir.is_dir()

                def notes_blank_menu():
                    page.evaluate("""() => {
                        const box = document.getElementById('notesTree');
                        const r = box.getBoundingClientRect();
                        box.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 30, clientY: r.bottom - 12 }));
                    }""")
                    expect(page.locator("#notesMenu")).to_be_visible()

                notes_blank_menu()
                assert page.locator("#notesMenu button").all_inner_texts() == ["新建笔记", "新建目录"]
                page.locator("#notesMenu button", has_text="新建目录").click()
                expect(page.locator("#notesInputModal")).to_be_visible()
                page.locator("#notesInput").fill("Web笔记目录")
                page.locator("#btnNotesInputOk").click()
                expect(page.locator("#notesInputModal")).to_be_hidden()
                expect(page.locator("#notesTree .notes-tree-group")).to_contain_text("Web笔记目录", timeout=10000)
                assert (notes_dir / "Web笔记目录").is_dir() and "我的笔记" not in page.locator("#notesTree").inner_text()

                notes_blank_menu()
                page.locator("#notesMenu button", has_text="新建笔记").click()
                page.locator("#notesInput").fill("根笔记")
                page.locator("#btnNotesInputOk").click()
                expect(page.locator("#notesTitle")).to_have_text("根笔记.md", timeout=10000)
                assert (notes_dir / "根笔记.md").is_file(), "空白右键新建默认 .md 笔记失败"
                expect(page.locator("#notesTree .notes-tree-note", has_text="根笔记.md")).to_be_visible()

                page.evaluate("""() => {
                    const el = document.querySelector('#notesTree .notes-tree-group');
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 30, clientY: r.top + 10 }));
                }""")
                expect(page.locator("#notesMenu")).to_be_visible()
                assert page.locator("#notesMenu button").all_inner_texts() == ["在此新建笔记", "新建目录", "重命名目录", "删除目录"]
                page.locator("#notesMenu button", has_text="在此新建笔记").click()
                page.locator("#notesInput").fill("Web富文本")
                page.locator("#btnNotesInputOk").click()
                expect(page.locator("#notesTitle")).to_have_text("Web富文本.md", timeout=10000)
                web_note = notes_dir / "Web笔记目录" / "Web富文本.md"
                assert web_note.is_file()
                expect(page.locator("#notesTree .notes-tree-note", has_text="Web富文本.md")).to_be_visible()
                print("PASS Web 笔记（v3.0.44）：无默认「我的笔记」根/新建按钮/格式下拉/大纲栏；标题下 7 项编辑工具栏（保存/加粗/代码块/文字颜色/背景色/字号/管理 ▼）同一行；管理菜单收纳导入导出与标签历史回收站备份目录；空白右键新建目录与默认 .md 笔记；目录右键在此新建笔记")

                expect(page.locator("#notesEditor")).to_have_attribute("contenteditable", "true")
                page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    ed.innerHTML = '<p>第一行</p><p>第二行 代码</p>';
                    ed.dispatchEvent(new Event('input', { bubbles: true }));
                }""")
                page.wait_for_timeout(100)

                def select_notes_line(index):
                    page.evaluate("""(idx) => {
                        const ed = document.getElementById('notesEditor');
                        const blocks = ed.querySelectorAll('p, pre, div');
                        const target = blocks[Math.min(idx, blocks.length - 1)] || ed;
                        const range = document.createRange();
                        range.selectNodeContents(target);
                        const sel = window.getSelection();
                        sel.removeAllRanges();
                        sel.addRange(range);
                        document.dispatchEvent(new Event('selectionchange'));
                    }""", index)
                    page.wait_for_timeout(60)

                select_notes_line(0)
                page.locator("#btnNotesBold").click()
                select_notes_line(0)
                page.locator("#notesColor").evaluate("el => { el.value = '#c0392b'; el.dispatchEvent(new Event('input', { bubbles: true })); }")
                select_notes_line(0)
                page.locator("#notesBg").evaluate("el => { el.value = '#fff3a3'; el.dispatchEvent(new Event('input', { bubbles: true })); }")
                select_notes_line(0)
                page.locator("#btnNotesSize").click()
                expect(page.locator("#notesSizeMenu")).to_be_visible()
                assert page.locator("#notesSizeMenu .notes-size-item").all_inner_texts() == ["12 px", "14 px", "16 px", "18 px", "20 px", "24 px", "28 px"]
                page.locator("#notesSizeMenu .notes-size-item", has_text="18 px").click()
                expect(page.locator("#notesSizeMenu")).to_be_hidden()
                page.wait_for_timeout(100)
                select_notes_line(1)
                page.locator("#btnNotesCode").click()
                page.wait_for_timeout(120)
                img_data_uri = "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode("ascii")
                page.evaluate("""(uri) => {
                    const ed = document.getElementById('notesEditor');
                    const p = document.createElement('p');
                    const img = document.createElement('img');
                    img.src = uri;
                    p.appendChild(img);
                    ed.appendChild(p);
                    ed.dispatchEvent(new Event('input', { bubbles: true }));
                }""", img_data_uri)
                page.wait_for_timeout(100)
                expect(page.locator("#notesDirty")).to_contain_text("未保存")
                page.locator("#notesEditor").focus()
                page.keyboard.press("Control+s")
                expect(page.locator("#notesDirty")).to_contain_text("已保存", timeout=10000)
                web_saved = web_note.read_text(encoding="utf-8")
                assert web_saved.startswith("<!-- itexe-notes-rich:v1 -->"), web_saved[:120]
                assert "<b><span style=\"color:#c0392b;background-color:#fff3a3;font-size:18px;\">第一行</span></b>" in web_saved, web_saved
                assert "<pre><code>第二行 代码</code></pre>" in web_saved, web_saved
                assert "<img src=\"data:image/png;base64," in web_saved, web_saved[:300]
                page.locator("#notesTree .notes-tree-note", has_text="根笔记.md").click()
                expect(page.locator("#notesTitle")).to_have_text("根笔记.md", timeout=10000)
                page.locator("#notesTree .notes-tree-note", has_text="Web富文本.md").click()
                expect(page.locator("#notesTitle")).to_have_text("Web富文本.md", timeout=10000)
                expect(page.locator("#notesEditor b, #notesEditor strong")).to_have_count(1)
                expect(page.locator("#notesEditor pre")).to_have_count(1)
                expect(page.locator("#notesEditor img")).to_have_count(1)
                assert page.locator("#notesEditor img").evaluate("img => img.complete && img.naturalWidth > 0")
                print("PASS Web 笔记富文本（v3.0.41）：加粗/字号/文字颜色/文字背景色/代码块/内嵌图片 保存为统一富文本 HTML 并重新加载显示")

                # v3.0.41 无选区点击「代码块」在光标处插入可填写代码块区域
                page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    ed.innerHTML = '<p>正文</p><p><br></p>';
                    ed.dispatchEvent(new Event('input', { bubbles: true }));
                    const p = ed.querySelectorAll('p')[1];
                    const r = document.createRange(); r.selectNodeContents(p); r.collapse(false);
                    const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
                    document.dispatchEvent(new Event('selectionchange'));
                }""")
                page.wait_for_timeout(80)
                page.locator("#btnNotesCode").click()
                page.wait_for_timeout(120)
                expect(page.locator("#notesEditor pre")).to_have_count(1)
                block_geo = page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    const pre = ed.querySelector('pre');
                    const sel = window.getSelection();
                    return { preText: (pre.innerText || '').trim(), caretInPre: !!(sel.anchorNode && (pre === sel.anchorNode || pre.contains(sel.anchorNode))) };
                }""")
                assert block_geo["preText"] == "" and block_geo["caretInPre"], block_geo
                page.keyboard.type("echo hi")
                page.wait_for_timeout(120)
                expect(page.locator("#notesEditor pre")).to_contain_text("echo hi")
                page.locator("#notesEditor").focus()
                page.keyboard.press("Control+s")
                expect(page.locator("#notesDirty")).to_contain_text("已保存", timeout=10000)
                web_block_saved = web_note.read_text(encoding="utf-8")
                assert "<pre><code>echo hi</code></pre>" in web_block_saved, web_block_saved
                page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    const pre = ed.querySelector('pre');
                    const r = document.createRange(); r.selectNodeContents(pre.querySelector('code') || pre); r.collapse(false);
                    const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
                    document.dispatchEvent(new Event('selectionchange'));
                }""")
                page.locator("#btnNotesCode").click()
                page.wait_for_timeout(120)
                expect(page.locator("#notesEditor pre")).to_have_count(0)
                print("PASS Web 代码块区域（v3.0.41）：无选区点击「代码块」在光标处插入可填写 <pre><code> 区域并可直接输入，光标在代码块内再次点击拆回普通段落")

                # v3.0.41 粘贴图片（剪贴板图片文件 → data URI，DOM Range 插入）
                img_count_before = page.locator("#notesEditor img").count()
                paste_b64 = base64.b64encode(png.read_bytes()).decode("ascii")
                page.evaluate("""(b64) => {
                    const bin = atob(b64);
                    const arr = new Uint8Array(bin.length);
                    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
                    const file = new File([arr], 'shot.png', {type: 'image/png'});
                    const dt = new DataTransfer();
                    dt.items.add(file);
                    const ed = document.getElementById('notesEditor');
                    ed.focus();
                    const range = document.createRange(); range.selectNodeContents(ed); range.collapse(false);
                    const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
                    const ev = new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData: dt});
                    ed.dispatchEvent(ev);
                }""", paste_b64)
                expect(page.locator("#notesEditor img")).to_have_count(img_count_before + 1, timeout=5000)
                assert page.locator("#notesEditor img").last.evaluate("img => img.src.startsWith('data:image/png;base64,')")
                page.locator("#notesEditor").focus()
                page.keyboard.press("Control+s")
                expect(page.locator("#notesDirty")).to_contain_text("已保存", timeout=10000)
                web_paste_saved = web_note.read_text(encoding="utf-8")
                assert "<img src=\"data:image/png;base64," in web_paste_saved, web_paste_saved[:400]
                print("PASS Web 粘贴图片（v3.0.41）：剪贴板图片文件粘贴事件插入内嵌 data URI 并随 Ctrl+S 保存")

                # ---- v3.0.43 Web 笔记体验优化：图片条 / 标签 / 搜索 / 标签筛选 / 自动保存 / 历史恢复 / Markdown 导入 / 回收站恢复（v3.0.44 起管理项在「管理」菜单内）
                def notes_manage_click(sel):
                    page.locator("#btnNotesManage").click()
                    expect(page.locator("#notesManageMenu")).to_be_visible()
                    page.locator(sel).click()
                    expect(page.locator("#notesManageMenu")).to_be_hidden()

                page.locator("#notesEditor img").first.click()
                expect(page.locator("#notesImgBar")).to_be_visible()
                page.locator("#notesImgBar [data-img-width='50']").click()
                page.locator("#notesImgBar [data-img-align='center']").click()
                assert page.locator("#notesEditor img").first.evaluate("img => img.getAttribute('data-width') + '|' + img.getAttribute('data-align')") == "50|center"
                page.locator("#notesEditor").focus()
                page.keyboard.press("Control+s")
                expect(page.locator("#notesDirty")).to_contain_text("已保存", timeout=10000)
                assert 'data-width="50"' in web_note.read_text(encoding="utf-8") and 'data-align="center"' in web_note.read_text(encoding="utf-8")
                notes_manage_click("#btnNotesTag")
                expect(page.locator("#notesInputModal")).to_be_visible()
                page.locator("#notesInput").fill("项目, 归档")
                page.locator("#btnNotesInputOk").click()
                expect(page.locator("#notesTags")).to_contain_text("#项目")
                page.locator("#notesSearch").fill("正文")
                expect(page.locator("#notesTree .notes-search-hit")).to_have_count(1, timeout=8000)
                expect(page.locator("#notesTree .notes-search-hit")).to_contain_text("Web富文本.md")
                page.locator("#notesSearch").fill("")
                expect(page.locator("#notesTree .notes-tree-note", has_text="Web富文本.md")).to_be_visible(timeout=8000)
                notes_manage_click("#btnNotesFilterTag")
                expect(page.locator("#notesMenu")).to_be_visible()
                page.locator("#notesMenu button", has_text="#项目").click()
                expect(page.locator("#notesTree .notes-search-hit")).to_have_count(1, timeout=8000)
                expect(page.locator("#notesTree .notes-search-hit")).to_contain_text("Web富文本.md")
                page.locator("#notesSearch").press("Escape")
                expect(page.locator("#notesTree .notes-tree-note", has_text="Web富文本.md")).to_be_visible(timeout=8000)
                page.locator("#notesTree .notes-tree-note", has_text="Web富文本.md").click()
                expect(page.locator("#notesTitle")).to_have_text("Web富文本.md", timeout=8000)
                page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    const p = document.createElement('p');
                    p.textContent = '自动保存E2E';
                    ed.appendChild(p);
                    ed.dispatchEvent(new Event('input', { bubbles: true }));
                }""")
                expect(page.locator("#notesDirty")).to_contain_text("自动保存", timeout=10000)
                assert "自动保存E2E" in web_note.read_text(encoding="utf-8"), "Web 自动保存未写入文件"
                notes_manage_click("#btnNotesHistory")
                expect(page.locator("#notesHistoryModal")).to_be_visible()
                expect(page.locator("#notesHistoryList .notes-history-item").first).to_be_visible(timeout=8000)
                page.locator("#notesHistoryList [data-history-restore]").first.click()
                expect(page.locator("#notesHistoryModal")).to_be_hidden(timeout=10000)
                expect(page.locator("#notesEditor")).not_to_contain_text("自动保存E2E", timeout=10000)
                expect(page.locator("#notesDirty")).to_contain_text("已保存", timeout=10000)
                page.locator("#notesTree .notes-tree-note", has_text="根笔记.md").click()
                expect(page.locator("#notesTitle")).to_have_text("根笔记.md", timeout=8000)
                md_in = data / "Web导入测试.md"
                md_in.write_text("# Web导入标题\n\n导入 **加粗** 内容\n", encoding="utf-8")
                page.locator("#notesImportFileInput").set_input_files(str(md_in))
                expect(page.locator("#notesTitle")).to_have_text("Web导入测试.md", timeout=10000)
                expect(page.locator("#notesEditor")).to_contain_text("Web导入标题")
                assert '<span style="font-size:24px;">Web导入标题</span>' in (notes_dir / "Web导入测试.md").read_text(encoding="utf-8")
                page.locator("#notesTree .notes-tree-note", has_text="Web导入测试.md").click(button="right")
                expect(page.locator("#notesMenu")).to_be_visible()
                page.locator("#notesMenu button", has_text="删除笔记").click()
                expect(page.locator("#notesTree .notes-tree-note", has_text="Web导入测试.md")).to_have_count(0, timeout=8000)
                assert not (notes_dir / "Web导入测试.md").exists(), "删除笔记未移出原位置"
                expect(page.locator("#btnNotesTrash")).to_be_hidden()
                notes_manage_click("#btnNotesTrash")
                expect(page.locator("#notesTrashModal")).to_be_visible()
                expect(page.locator("#notesTrashList .notes-trash-item").first).to_contain_text("Web导入测试.md", timeout=8000)
                page.locator("#notesTrashList [data-trash-restore]").first.click()
                expect(page.locator("#notesTrashList .notes-trash-item")).to_have_count(0, timeout=10000)
                page.locator("#btnNotesTrashClose").click()
                expect(page.locator("#notesTrashModal")).to_be_hidden()
                expect(page.locator("#notesTree .notes-tree-note", has_text="Web导入测试.md")).to_be_visible(timeout=8000)
                print("PASS Web 笔记体验优化（v3.0.43）：图片条调宽/居中并保存、编辑标签与标签筛选、全文搜索、停止输入自动保存、版本历史预览与一键恢复、Markdown 导入、回收站软删除与恢复")

                # ---- v3.0.44 Web 新增：侧栏收起 / 网址识别与点击跳转 / 管理菜单 / 四套主题（含墨水主题黑白笔记）/ 常用工具页
                assert page.locator("#btnNotesToggleSide").is_visible()
                expect(page.locator("#notesWorkspace")).not_to_have_class(re.compile(r"notes-side-collapsed"))
                page.locator("#btnNotesToggleSide").click()
                expect(page.locator("#notesWorkspace")).to_have_class(re.compile(r"notes-side-collapsed"))
                expect(page.locator("#notesTree")).to_be_hidden()
                page.locator("#btnNotesToggleSide").click()
                expect(page.locator("#notesTree")).to_be_visible()

                page.locator("#notesTree .notes-tree-note", has_text="Web富文本.md").click()
                expect(page.locator("#notesTitle")).to_have_text("Web富文本.md", timeout=8000)
                page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    const p = document.createElement('p');
                    p.textContent = '访问 https://example.com/web-link 查看';
                    ed.appendChild(p);
                    ed.dispatchEvent(new Event('input', { bubbles: true }));
                }""")
                expect(page.locator("#notesEditor a.notes-link")).to_have_count(1, timeout=5000)
                expect(page.locator("#notesEditor a.notes-link")).to_have_attribute("href", "https://example.com/web-link")
                page.locator("#notesEditor a.notes-link").click()
                expect(page.locator("#toast")).to_contain_text("已打开网址：https://example.com/web-link", timeout=5000)
                print("PASS Web 笔记（v3.0.44）：☰ 可收起/展开左侧目录栏；输入的网址自动识别为可点击链接并直接打开（干跑）")

                # ---- v3.0.45 Web 新增：编辑区 Ctrl+A 全选 / Ctrl+B 加粗（不选中页面其余界面）
                page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    ed.innerHTML = '<p>第一段</p><p>第二段</p>';
                    ed.dispatchEvent(new Event('input', { bubbles: true }));
                }""")
                page.wait_for_timeout(80)
                page.locator("#notesEditor").focus()
                page.keyboard.press("Control+a")
                sel_info = page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    const sel = window.getSelection();
                    return { text: sel ? sel.toString() : '', inside: !!(sel && sel.rangeCount && ed.contains(sel.getRangeAt(0).commonAncestorContainer)) };
                }""")
                assert sel_info["inside"] and "第一段" in sel_info["text"] and "第二段" in sel_info["text"], sel_info
                page.keyboard.press("Control+b")
                page.wait_for_timeout(150)
                bold_state = page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    const hasTag = ed.querySelectorAll('b, strong, span[style*="font-weight"]').length > 0;
                    let cmd = false;
                    try { cmd = document.queryCommandState('bold'); } catch (e) { cmd = false; }
                    return { hasTag: hasTag, cmd: cmd, html: ed.innerHTML.slice(0, 160) };
                }""")
                assert bold_state["hasTag"] or bold_state["cmd"], bold_state
                print("PASS Web 笔记快捷操作（v3.0.45）：编辑区 Ctrl+A 全选仅选中笔记正文（不选中页面其余界面），Ctrl+B 加粗生效")

                # ---- v3.0.46 Web 新增：目录右键重命名目录（同步目录树、磁盘目录与当前笔记路径）
                page.evaluate("""() => {
                    const el = Array.from(document.querySelectorAll('#notesTree .notes-tree-group')).find(x => (x.textContent || '').includes('Web笔记目录'));
                    const r = el.getBoundingClientRect();
                    el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.left + 30, clientY: r.top + 10 }));
                }""")
                expect(page.locator("#notesMenu")).to_be_visible()
                assert page.locator("#notesMenu button").all_inner_texts() == ["在此新建笔记", "新建目录", "重命名目录", "删除目录"]
                page.locator("#notesMenu button", has_text="重命名目录").click()
                expect(page.locator("#notesInputModal")).to_be_visible()
                assert page.locator("#notesInputTitle").inner_text() == "重命名目录"
                assert page.locator("#notesInputSub").is_hidden()
                prompt_box = page.locator("#notesInputModal .notes-prompt-modal").bounding_box()
                assert prompt_box and 396 <= prompt_box["width"] <= 404 and prompt_box["height"] <= 175, prompt_box
                assert page.locator("#notesInput").input_value() == "Web笔记目录"
                page.locator("#notesInput").fill("Web笔记目录改名")
                page.locator("#btnNotesInputOk").click()
                expect(page.locator("#notesInputModal")).to_be_hidden()
                expect(page.locator("#notesTree .notes-tree-group", has_text="Web笔记目录改名")).to_be_visible(timeout=10000)
                assert (notes_dir / "Web笔记目录改名").is_dir() and not (notes_dir / "Web笔记目录").exists()
                assert (notes_dir / "Web笔记目录改名" / "Web富文本.md").is_file()
                expect(page.locator("#notesTitle")).to_have_text("Web富文本.md", timeout=8000)
                print("PASS Web 笔记目录重命名（v3.0.46）：目录右键菜单新增重命名目录，输入新名称后同步重命名目录与其中笔记并刷新目录树与当前笔记路径")
                print("PASS Web 笔记输入弹窗比例（v3.0.47）：新建目录 / 新建笔记 / 重命名共用弹窗收紧为 400px 宽，无说明文字时隐藏说明行，标题 / 输入框 / 按钮间距协调")

                page.evaluate("""() => {
                    const ed = document.getElementById('notesEditor');
                    ed.innerHTML = '<p><span id="inkProbe" style="color:#c0392b;background-color:#fff3a3;">彩色文字</span></p>';
                    ed.dispatchEvent(new Event('input', { bubbles: true }));
                }""")
                page.wait_for_timeout(80)
                theme_geo = page.evaluate("""() => {
                    const t = document.getElementById('themePicker').getBoundingClientRect();
                    const m = document.getElementById('modelPill').closest('.model-picker').getBoundingClientRect();
                    return { themeRight: t.right, modelLeft: m.left, sameRow: Math.abs(t.top - m.top) < 30 };
                }""")
                assert theme_geo["themeRight"] <= theme_geo["modelLeft"] + 1 and theme_geo["sameRow"], theme_geo
                bg_expect = {"night": "#0f1419", "eye": "#e9e2cf", "ink": "#f1f1f1", "default": "#f3f4f6"}
                label_expect = {"night": "黑夜主题", "eye": "护眼", "ink": "墨水", "default": "默认"}
                for theme_name in ("night", "eye", "ink", "default"):
                    page.locator("#btnTheme").click()
                    expect(page.locator("#themeMenu")).to_be_visible()
                    page.locator('#themeMenu .theme-item[data-theme="%s"]' % theme_name).click()
                    expect(page.locator("html")).to_have_attribute("data-theme", theme_name)
                    expect(page.locator("#themeLabel")).to_have_text(label_expect[theme_name])
                    got_bg = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim().toLowerCase()")
                    assert got_bg == bg_expect[theme_name], (theme_name, got_bg)
                    if theme_name == "night":
                        modal_bg = page.evaluate("getComputedStyle(document.querySelector('#notesHistoryModal .modal')).backgroundColor")
                        assert modal_bg == "rgb(22, 29, 36)", modal_bg
                        assert wait_for(lambda: api(page, "/api/ui-state").get("theme") == "night", 10), "主题未写入 ui_state"
                    if theme_name == "ink":
                        ink_style = page.evaluate("""() => {
                            const s = document.getElementById('inkProbe');
                            const cs = getComputedStyle(s);
                            return { color: cs.color, bg: cs.backgroundColor };
                        }""")
                        assert ink_style["color"] == "rgb(17, 17, 17)" and ink_style["bg"] in ("rgba(0, 0, 0, 0)", "rgb(255, 255, 255)"), ink_style
                    if theme_name == "default":
                        back_color = page.evaluate("getComputedStyle(document.getElementById('inkProbe')).color")
                        assert back_color == "rgb(192, 57, 43)", back_color
                assert wait_for(lambda: api(page, "/api/ui-state").get("theme") == "default", 10), "主题恢复默认未写入 ui_state"
                print("PASS Web 主题（v3.0.44）：顶栏模型按钮左侧主题按钮；默认 / 黑夜主题 / 护眼 / 墨水四套主题切换主界面与弹窗配色并写入 ui_state；墨水主题下笔记彩色文字与背景强制黑白，切回默认恢复原色")

                page.locator("#btnQuickTools").click()
                expect(page.locator("#panelTools")).to_be_visible()
                expect(page.locator("#btnQuickTools")).to_have_class(re.compile(r"\bactive\b"))
                expect(page.locator("#toolsEmpty")).to_be_visible()
                # v3.0.47：常用工具说明性文字已移除（顶部说明段 / 空状态说明 / 表单目标长示例 / 底部 CMD 示例）
                assert page.locator("#panelTools .tools-sub, #panelTools .tools-form-hint").count() == 0
                assert page.locator("#toolsEmpty").inner_text().strip() == "还没有常用工具"
                page.locator("#btnToolsToggleForm").click()
                expect(page.locator("#toolsForm")).to_be_visible()
                assert page.locator("#toolsForm .tools-form-target").inner_text().strip() == "目标"
                assert "CMD 示例" not in page.locator("#toolsForm").inner_text()
                expect(page.locator("#toolTarget")).to_be_focused()
                page.locator("#toolName").fill("控制面板")
                page.locator("#toolKind").select_option("auto")
                page.locator("#toolTarget").fill("control")
                page.locator("#btnToolsAdd").click()
                expect(page.locator("#toolsGrid .tool-card")).to_have_count(1, timeout=10000)
                expect(page.locator("#toolsGrid .tool-card")).to_contain_text("控制面板")
                expect(page.locator("#toolsForm")).to_be_hidden()
                assert (data / "quick_tools.json").is_file()
                # v3.0.45：卡片为圆角正方形，仅展示图标 + 名称（不再在卡片里直接放打开 / 删除按钮与路径文字）
                tool_box = page.locator("#toolsGrid .tool-card").first.bounding_box()
                assert tool_box and abs(tool_box["width"] - tool_box["height"]) <= 2 and 110 <= tool_box["width"] <= 140, tool_box
                card_style = page.evaluate("""() => {
                    const c = document.querySelector('#toolsGrid .tool-card');
                    const cs = getComputedStyle(c);
                    return { radius: parseFloat(cs.borderTopLeftRadius), kids: Array.from(c.children).map(x => x.className || x.tagName) };
                }""")
                # v3.0.58 设计规范：卡片圆角统一为 --radius-card（12px）
                assert card_style["radius"] >= 12 and card_style["kids"] == ["tool-icon", "tool-name"], card_style
                assert page.locator("#toolsGrid .tool-card .tool-del, #toolsGrid .tool-card .tool-target, #toolsGrid .tool-card .tool-kind").count() == 0
                page.locator("#toolsGrid .tool-card").click()
                expect(page.locator("#toast")).to_contain_text("已打开：控制面板", timeout=5000)
                tool_file = root / "web-tool.txt"
                tool_file.write_text("tool content", encoding="utf-8")
                page.locator("#toolsFileInput").set_input_files(str(tool_file))
                expect(page.locator("#toolsGrid .tool-card")).to_have_count(2, timeout=10000)
                expect(page.locator("#toolsGrid")).to_contain_text("web-tool")
                # 右键菜单：打开 / 编辑… / 删除（不再使用卡片右上角删除按钮）
                page.locator("#toolsGrid .tool-card", has_text="web-tool").click(button="right")
                expect(page.locator("#toolsMenu")).to_be_visible()
                menu_texts = page.locator("#toolsMenu button .ssh-ctx-label").all_inner_texts()
                assert menu_texts == ["打开", "编辑…", "删除"], menu_texts
                page.locator("#toolsMenu button", has_text="编辑…").click()
                expect(page.locator("#toolEditModal")).to_be_visible()
                expect(page.locator("#toolEditName")).to_have_value("web-tool")
                page.locator("#toolEditName").fill("web-tool-2")
                page.locator("#toolEditKind").select_option("command")
                page.locator("#toolEditTarget").fill("control")
                page.locator("#btnToolEditSave").click()
                expect(page.locator("#toolEditModal")).to_be_hidden(timeout=8000)
                card_titles = page.locator("#toolsGrid .tool-card .tool-name").all_inner_texts()
                assert "web-tool-2" in card_titles and "web-tool" not in card_titles, card_titles
                updated_tools = api(page, "/api/quick-tools")["tools"]
                updated_tool = next(x for x in updated_tools if x["name"] == "web-tool-2")
                assert updated_tool["target"] == "control" and updated_tool["kind"] == "command", updated_tool
                # 右键 → 删除（页面已有全局 dialog 自动确认处理）
                page.locator("#toolsGrid .tool-card", has_text="web-tool-2").click(button="right")
                expect(page.locator("#toolsMenu")).to_be_visible()
                page.locator("#toolsMenu button", has_text="删除").click()
                expect(page.locator("#toolsGrid .tool-card")).to_have_count(1, timeout=10000)
                page.locator("#toolsGrid .tool-card").click(button="right")
                expect(page.locator("#toolsMenu")).to_be_visible()
                page.locator("#toolsMenu button", has_text="删除").click()
                expect(page.locator("#toolsGrid .tool-card")).to_have_count(0, timeout=10000)
                expect(page.locator("#toolsEmpty")).to_be_visible()
                print("PASS Web 常用工具（v3.0.44）：主界面笔记右侧「常用工具」页签内嵌打开，可手动添加 CMD 命令（control）并打开（干跑）、选择文件上传、删除")
                print("PASS Web 常用工具卡片与表单（v3.0.45）：卡片为圆角正方形（仅图标 + 名称），右键菜单支持打开 / 编辑… / 删除，编辑可修改名称 / 类型 / 目标路径并即时刷新")
                print("PASS Web 常用工具说明文字精简（v3.0.47）：移除顶部说明段、空状态说明、目标字段长示例与表单底部 CMD 示例，添加与编辑弹窗标签统一为简洁的 名称（可选）/ 类型 / 目标")

                page.locator('#mainTabs [data-tab="chat"]').click()
                expect(page.locator("#panelSsh")).to_be_hidden()
                expect(page.locator("#panelChat")).to_be_visible()
                expect(page.locator("#tabSsh")).not_to_have_class(re.compile(r"\bactive\b"))
                page.locator("#fileInput").set_input_files([str(attachment), str(png)])
                expect(page.locator("#attachStrip .thumb")).to_have_count(2, timeout=10000)
                expect(page.locator("#attachStrip img")).to_have_attribute("src", re.compile(r'^blob:'))
                page.locator("#input").fill("请检查并给出测试修复建议")
                page.locator("#btnSend").click()
                expect(page.locator(".msg.assistant .md").last).to_contain_text("一句话结论", timeout=120000)
                expect(page.locator(".msg.assistant .md table").last).to_be_visible()
                expect(page.locator(".proposal-chip")).to_be_visible()
                expect(page.locator(".user-images img")).to_have_attribute("src", re.compile(r'^blob:'))
                assert page.locator(".user-images img").evaluate("img => img.complete && img.naturalWidth > 0")
                assert len(api(page, "/api/fixes")["fixes"]) == 1
                print("PASS 远程体检、命令、图片和文档、多轮工具调用、流式 Markdown")
                # v3.0.52：对话滚动渲染修复（移除 content-visibility 离屏占位；滚动不跳动；回答结束后停在底部）
                page.wait_for_timeout(250)
                _v52_style = page.evaluate("""() => {
                    const feed = document.querySelector('#feed');
                    const msgs = Array.from(document.querySelectorAll('#feed .msg'));
                    const cont = (el) => getComputedStyle(el).contentVisibility || 'visible';
                    const table = document.querySelector('#feed .md table');
                    return {
                        feedScrollBehavior: getComputedStyle(feed).scrollBehavior,
                        msgCount: msgs.length,
                        contentVis: msgs.map(cont),
                        mdContentVis: msgs.map(m => cont(m.querySelector('.md') || m)),
                        tableCont: table ? cont(table.closest('.md-table-wrap') || table) : '',
                        hasOffscreen: !!document.querySelector('.md-offscreen'),
                        atBottom: (feed.scrollHeight - feed.scrollTop - feed.clientHeight) <= 120
                    };
                }""")
                assert _v52_style["feedScrollBehavior"] == "auto", _v52_style
                assert _v52_style["msgCount"] >= 2, _v52_style
                assert all(v == "visible" for v in _v52_style["contentVis"] + _v52_style["mdContentVis"]), _v52_style
                assert _v52_style["tableCont"] in ("", "visible") and not _v52_style["hasOffscreen"], _v52_style
                assert _v52_style["atBottom"] is True, _v52_style
                print("PASS 对话滚动渲染（v3.0.52）：.msg / .md / 表格不使用 content-visibility 离屏占位，对话流滚动为 auto，含表格回答结束后自动停留在底部")

                page.locator('.approve-btn[data-action="approve"]').click()

                assert wait_for(lambda: api(page, "/api/fixes")["fixes"][0]["status"] == "done", 120)
                page.locator('#rpTabs [data-rp="ops"]').click()
                expect(page.locator('[data-action="rollback"]')).to_be_visible(timeout=30000)
                page.locator('[data-action="rollback"]').click()
                assert wait_for(lambda: api(page, "/api/fixes")["fixes"][0].get("rollback_status") == "done", 120)
                device_id = api(page, "/api/devices")["devices"][0]["id"]
                report = page.evaluate("""async id => { const res=await fetch('/api/report?scope=current&device_id='+encodeURIComponent(id)); return { status: res.status, text: await res.text() }; }""", device_id)
                fix = api(page, "/api/fixes")["fixes"][0]
                assert report["status"] == 200 and "回归测试电脑" in report["text"] and "已还原" in report["text"], (report["status"], report["text"][-1000:], fix.get("rollback_status"), fix.get("device_name"), device_id)
                assert "rollback executed" in fix["rollback_stdout"]
                assert list((data / "backups").iterdir())
                page.locator("#btnReport").click()
                page.locator("#reportCurrent").click()
                exported_report = root / "report.md"
                _dlg_current = []
                save_native_dialog(host.pid, exported_report, _dlg_current)
                assert re.fullmatch(r"排障报告_当前设备_\d{8}_\d{4}\.md", _dlg_current[0]), _dlg_current
                assert "已还原" in exported_report.read_text(encoding="utf-8")
                print("PASS 远程审批、备份、还原及当前设备报告")
                # v3.0.55：宿主导出对话框默认文件名：当前会话 AI诊断_主机名_IP地址_年月日时分秒.md；全部设备保持排障报告原名
                exp_session = api(page, "/api/report/filename?scope=session&device_id=" + device_id)["filename"]
                page.locator("#btnReport").click()
                page.locator("#reportSession").click()
                exported_session = root / "session-report.md"
                _dlg_session = []
                save_native_dialog(host.pid, exported_session, _dlg_session)
                assert re.fullmatch(r"AI诊断_.+_.+_\d{14}\.md", _dlg_session[0]), _dlg_session
                assert re.sub(r"\d{14}\.md$", "", _dlg_session[0]) == re.sub(r"\d{14}\.md$", "", exp_session), (_dlg_session, exp_session)
                assert exported_session.exists() and exported_session.stat().st_size > 100, exported_session
                page.locator("#btnReport").click()
                page.locator("#reportAll").click()
                exported_all = root / "all-report.md"
                _dlg_all = []
                save_native_dialog(host.pid, exported_all, _dlg_all)
                assert re.fullmatch(r"排障报告_全部设备_\d{8}_\d{4}\.md", _dlg_all[0]), _dlg_all
                print("PASS 宿主导出报告默认文件名（v3.0.55）：当前会话 AI诊断_主机名_IP地址_年月日时分秒.md，当前设备 / 全部设备保持排障报告原名")

                hwnd = native.wait_window(lambda title, w, h: title == "Windows AI助手-管理端", 10, host.pid)[0]
                u = native._user32_typed()
                from ctypes import wintypes as wt
                u.IsWindowEnabled.argtypes = [wt.HWND]
                u.IsWindowEnabled.restype = wt.BOOL
                u.ShowWindowAsync.argtypes = [wt.HWND, ctypes.c_int]
                u.ShowWindowAsync.restype = wt.BOOL
                assert native._wait_until(lambda: bool(u.IsWindowEnabled(hwnd)), 10), "main window remained disabled after file dialog"
                time.sleep(0.3)
                for _ in range(3):
                    u.ShowWindowAsync(hwnd, 6)  # SW_MINIMIZE
                    assert native._wait_until(lambda: bool(u.IsIconic(hwnd)), 5), "native minimize did not complete"
                    u.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
                    assert native._wait_until(lambda: not u.IsIconic(hwnd) and u.IsWindowVisible(hwnd), 5), "native restore did not complete"
                expect(page.locator(".msg.assistant .md").last).to_contain_text("一句话结论")
                # v3.0.54：远程主机对话保存在该主机独立的 device_history 中，本机 history.json 保持本机会话
                remote_history = api(page, "/api/chat/history?limit=50&device_id=" + device_id)
                assert remote_history.get("device_id") == device_id
                assert any("一句话结论" in (m.get("text") or "") for m in remote_history.get("messages") or []), remote_history
                page.evaluate("window.chrome.webview.postMessage({type:'exit'})")
                host.wait(timeout=15)
                assert json.loads((data / "history.json").read_text(encoding="utf-8")) == []
                assert any("一句话结论" in p.read_text(encoding="utf-8") for p in (data / "device_history").glob("*.json"))
                print("PASS 三次任务栏恢复保留页面与历史数据，原生退出正常")
        finally:
            for proc in reversed(procs):
                native.kill_tree(proc)


if __name__ == "__main__":
    main()
