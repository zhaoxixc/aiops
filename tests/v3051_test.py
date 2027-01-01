"""v3.0.51 回归测试：数据维护弹窗按钮功能与布局整理（三端）+ 客户端开机自启（默认启用）。

覆盖：
- 版本号同步（native 3.0.54 / app 1.44，保留 v3.0.50 / v1.40 等历史文档）与 README / 使用说明 / 指南发布说明；
- 数据维护按钮对应的后端与接口：占用统计、六项保留策略保存 / 回读 / 截断、五类清理的预览（不删除）与执行
  （临时文件 / 旧截图 / 主机信息报告 / 日志轮转 / 旧备份含受保护方案跳过，清理后返回最新统计）、打开数据目录、远程审计接口；
- 客户端开机自启：默认启用（agent.json 缺失 / 无 autostart 字段按 True）、开关持久化且保留配对码字段、
  启动命令带 --autostart、HKCU Run 注册表项写入 / 删除 / 启动同步 / ITEXE_AUTOSTART_DISABLE 跳过（使用独立测试子键，不触碰真实启动项）、
  客户端三端相关静态锚点（agent.py / autostart.py / about_help.py / 卸载清理）；
- 三端数据维护弹窗布局静态锚点：原生统计卡片通栏 + 等宽 5 按钮行 + 左右分组底栏（含原生回归断言与 PASS 行）；
  Tk 卡片通栏 + 等宽 5 按钮行 + 左侧辅助入口 / 右侧保存与关闭；Web 弹窗加宽 / 5 列等宽清理行 / 底栏分组 / Esc 按叠加顺序关闭；
- C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3051_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3051_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"

from app import maintenance, state  # noqa: E402
from app.desktop import agent as agent_ui, autostart  # noqa: E402
import server  # noqa: E402

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def missing(src, keys):
    return [k for k in keys if k not in src]


def present(src, keys):
    return [k for k in keys if k in src]


def make_req(base):
    def req(method, path, body=None, timeout=60):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                content = resp.read().decode("utf-8", "replace")
                try:
                    return resp.status, json.loads(content)
                except Exception:  # noqa: BLE001
                    return resp.status, content
        except urllib.error.HTTPError as e:
            content = e.read().decode("utf-8", "replace")
            try:
                return e.code, json.loads(content)
            except Exception:  # noqa: BLE001
                return e.code, content
    return req


def touch(path: Path, data: bytes = b"x", age_days: float = 0.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if age_days:
        ts = time.time() - age_days * 86400.0
        os.utime(path, (ts, ts))


def _cleanup_test_reg_key(winreg, key_path: str) -> None:
    for sub in (key_path, key_path.rsplit("\\", 1)[0]):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
        except OSError:
            pass


def main():
    global passed
    print("== 1. 版本号同步与文档 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.51.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.51 / v1.41 数据维护布局整理与客户端开机自启并保留 v3.0.50 / v1.40 历史记录",
          all(k in build_native for k in ("运行数据维护弹窗布局整理与按钮功能校验、客户端开机自启（v3.0.51",
                                          "原生 v3.0.51", "桌面版 v1.41",
                                          "SSH 终端工具栏精简、拖拽上传、主机密码保存与常用快捷键（v3.0.50",
                                          "原生 v3.0.50", "桌面版 v1.40"))
          and all(k in readme for k in ("v3.0.51", "Setup-3.0.51.exe", "v1.41", "运行数据维护", "开机自启",
                                        "### v3.0.51 原生管理端安装版", "### v3.0.50 原生管理端安装版（历史版本",
                                        "最新版为 v3.0.51", "v3.0.50", "Setup-3.0.50.exe", "v1.40",
                                        "### v3.0.49 原生管理端安装版（历史版本", "v3.0.49"))
          and all(k in usage_txt for k in ("v1.41 更新", "v3.0.51", "开机自启", "分类清理", "等宽",
                                           "v1.40 更新", "v3.0.50", "移除「清屏」「重连」「断开」"))
          and "Handoff 文档：Windows AI助手 v3.0.51 / v1.41" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    print("== 2. 数据维护后端与接口（按钮对应功能） ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    req = make_req(f"http://127.0.0.1:{httpd.server_port}")
    try:
        st0, r0 = req("GET", "/api/maintenance")
        stats0 = (r0 or {}).get("stats") or {}
        check("GET /api/maintenance 返回完整占用分类（总量/主体/备份/临时/截图/主机信息/日志）与默认保留策略",
              st0 == 200 and bool(r0.get("ok"))
              and all(k in stats0 for k in ("total", "records", "backups", "tmp", "screenshots", "hostinfo", "logs"))
              and all(k in (stats0.get("policy") or {}) for k in maintenance.POLICY_DEFAULTS)
              and (r0.get("policy") or {}).get("backup_keep_days") == 90,
              str(stats0)[:200])

        stp, rp = req("POST", "/api/maintenance/policy", {
            "backup_keep_days": 45, "backup_keep_latest": 12,
            "screenshot_keep_days": 7, "screenshot_keep_latest": 50,
            "hostinfo_keep_days": 60, "hostinfo_keep_latest": 20})
        saved_pol = (rp or {}).get("policy") or {}
        st1, r1 = req("GET", "/api/maintenance")
        clamped = maintenance.save_policy({"backup_keep_days": "bad", "screenshot_keep_latest": 999999})
        check("POST /api/maintenance/policy 保存六项保留策略并持久化（GET 回读一致；非法值保留原值、超限截断）",
              stp == 200 and bool(rp.get("ok")) and saved_pol.get("backup_keep_days") == 45
              and saved_pol.get("backup_keep_latest") == 12 and saved_pol.get("screenshot_keep_days") == 7
              and saved_pol.get("screenshot_keep_latest") == 50 and saved_pol.get("hostinfo_keep_days") == 60
              and saved_pol.get("hostinfo_keep_latest") == 20
              and (r1.get("policy") or {}).get("backup_keep_days") == 45
              and (r1.get("policy") or {}).get("hostinfo_keep_latest") == 20
              and clamped.get("backup_keep_days") == 45 and clamped.get("screenshot_keep_latest") == 5000
              and maintenance.POLICY_PATH.exists(),
              str(saved_pol)[:200])
        req("POST", "/api/maintenance/policy", dict(maintenance.POLICY_DEFAULTS))

        tmp_probe = maintenance.TMP_DIR / "v3051-tmp-probe.tmp"
        touch(tmp_probe, b"tmp-data")
        shot_old = maintenance.SCREENSHOT_DIR / "v3051-old.png"
        touch(shot_old, b"old-shot", age_days=10)
        shot_new = maintenance.SCREENSHOT_DIR / "v3051-new.png"
        touch(shot_new, b"new-shot")
        host_old = maintenance.HOSTINFO_DIR / "v3051-old.txt"
        touch(host_old, b"old-host", age_days=200)
        host_new = maintenance.HOSTINFO_DIR / "v3051-new.txt"
        touch(host_new, b"new-host")
        old_backups = []
        for name in ("v3051-old-a", "v3051-old-b"):
            d = maintenance.BACKUP_DIR / name
            touch(d / "snap.txt", b"snap", age_days=200)
            ts = time.time() - 200 * 86400.0
            os.utime(d, (ts, ts))
            old_backups.append(d)
        protect = maintenance.BACKUP_DIR / "v3051-protect"
        touch(protect / "snap.txt", b"protected", age_days=300)
        ts = time.time() - 300 * 86400.0
        os.utime(protect, (ts, ts))
        state.save_fixes([{"id": "v3051-protect", "title": "受保护方案（待确认）", "status": "pending"}]
                         + (state.load_fixes() or []))
        log_probe = maintenance.DATA_DIR / "server.log"
        log_probe.write_bytes(b"L" * (maintenance.MAX_LOG_BYTES + 64))

        stpv, rpv = req("POST", "/api/maintenance/preview", {
            "targets": ["tmp", "screenshots", "hostinfo", "logs", "backups"],
            "keep_days": 30, "keep_latest": 0,
            "screenshots_days": 1, "screenshots_latest": 0,
            "hostinfo_days": 30, "hostinfo_latest": 0})
        pacts = ((rpv or {}).get("preview") or {}).get("actions") or {}
        check("POST /api/maintenance/preview 五类清理预览：临时文件 1 / 旧截图 1 / 旧主机信息 1 / 日志轮转 1 / 旧备份 2（受保护方案跳过 1），且预览不删除任何文件",
              stpv == 200 and bool(rpv.get("ok"))
              and pacts.get("tmp", {}).get("removed") == 1
              and pacts.get("screenshots", {}).get("removed") == 1
              and pacts.get("hostinfo", {}).get("removed") == 1
              and pacts.get("logs", {}).get("rotated") == 1
              and pacts.get("backups", {}).get("removed") == 2
              and pacts.get("backups", {}).get("skipped") == 1
              and tmp_probe.exists() and shot_old.exists() and host_old.exists()
              and old_backups[0].exists() and protect.exists() and log_probe.exists(),
              str(pacts)[:300])

        stc, rc = req("POST", "/api/maintenance/cleanup", {"targets": ["tmp"]})
        a1 = ((rc or {}).get("result") or {}).get("actions") or {}
        stats_after_tmp = ((rc or {}).get("result") or {}).get("stats") or {}
        check("POST /api/maintenance/cleanup（清理临时文件）：删除 data/tmp 探针并返回最新统计（tmp 归零）",
              stc == 200 and a1.get("tmp", {}).get("removed") == 1 and not tmp_probe.exists()
              and (stats_after_tmp.get("tmp") or {}).get("files") == 0,
              str(rc)[:200])

        stc, rc = req("POST", "/api/maintenance/cleanup", {"targets": ["screenshots"], "screenshots_days": 1, "screenshots_latest": 0})
        a2 = ((rc or {}).get("result") or {}).get("actions") or {}
        check("POST /api/maintenance/cleanup（清理旧截图）：按保留天数删除旧图、保留最新截图",
              stc == 200 and a2.get("screenshots", {}).get("removed") == 1
              and not shot_old.exists() and shot_new.exists(),
              str(rc)[:200])

        stc, rc = req("POST", "/api/maintenance/cleanup", {"targets": ["hostinfo"], "hostinfo_days": 30, "hostinfo_latest": 0})
        a3 = ((rc or {}).get("result") or {}).get("actions") or {}
        check("POST /api/maintenance/cleanup（清理主机信息）：按保留天数删除旧报告、保留最新报告",
              stc == 200 and a3.get("hostinfo", {}).get("removed") == 1
              and not host_old.exists() and host_new.exists(),
              str(rc)[:200])

        stc, rc = req("POST", "/api/maintenance/cleanup", {"targets": ["logs"]})
        a4 = ((rc or {}).get("result") or {}).get("actions") or {}
        rotated_1 = maintenance.DATA_DIR / "server.log.1"
        check("POST /api/maintenance/cleanup（轮转超限日志）：超过 2MB 的 server.log 轮转为 .1 历史文件、不删除日志内容",
              stc == 200 and a4.get("logs", {}).get("rotated") == 1
              and not log_probe.exists() and rotated_1.exists()
              and rotated_1.stat().st_size == maintenance.MAX_LOG_BYTES + 64,
              str(rc)[:200])

        stc, rc = req("POST", "/api/maintenance/cleanup", {"targets": ["backups"], "keep_days": 30, "keep_latest": 0})
        a5 = ((rc or {}).get("result") or {}).get("actions") or {}
        check("POST /api/maintenance/cleanup（一键清理旧备份）：删除 2 个过期旧备份，待确认方案的受保护备份始终保留",
              stc == 200 and a5.get("backups", {}).get("removed") == 2
              and a5.get("backups", {}).get("skipped") == 1
              and not old_backups[0].exists() and not old_backups[1].exists() and protect.exists(),
              str(rc)[:200])

        with patch.object(maintenance, "open_data_dir", return_value={"path": str(maintenance.DATA_DIR)}):
            sto, ro = req("POST", "/api/maintenance/open-data-dir", {})
        sta, ra = req("GET", "/api/remote/audit?limit=5")
        check("打开数据目录接口返回 data 路径；远程审计接口返回 entries/path（对应「远程审计…」入口按钮）",
              sto == 200 and bool(ro.get("ok")) and ro.get("path") == str(maintenance.DATA_DIR)
              and sta == 200 and bool(ra.get("ok")) and isinstance(ra.get("entries"), list) and "path" in ra,
              f"{ro} / {str(ra)[:160]}")
    finally:
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:  # noqa: BLE001
            pass

    print("== 3. 客户端开机自启（默认启用） ==")
    flag_dir = Path(tempfile.mkdtemp(prefix="itexe_v3051_auto_"))
    flag_path = flag_dir / "agent.json"
    check("客户端开机自启默认启用：agent.json 不存在或缺少 autostart 字段时 enabled() 为 True",
          autostart.enabled(flag_path) is True
          and not flag_path.exists(),
          f"exists={flag_path.exists()}")
    autostart.save_flag(False, flag_path)
    raw_false = json.loads(flag_path.read_text(encoding="utf-8"))
    after_false = autostart.enabled(flag_path)
    autostart.save_flag(True, flag_path)
    raw_true = json.loads(flag_path.read_text(encoding="utf-8"))
    check("save_flag 持久化开机自启开关（False → enabled() 为 False；True → True），字段写入 agent.json",
          raw_false.get("autostart") is False and after_false is False
          and raw_true.get("autostart") is True and autostart.enabled(flag_path) is True,
          f"{raw_false} / {raw_true}")
    bad_vals = []
    for raw_val, expect in (("off", False), ("0", False), ("", False), ("on", True), (None, True), (1, True)):
        fp = flag_dir / ("bad_%s.json" % str(raw_val))
        fp.write_text(json.dumps({"autostart": raw_val}), encoding="utf-8")
        bad_vals.append(autostart.enabled(fp) == expect)
    check("开机自启开关解析容错：off / 0 / 空串按关闭处理，on / null / 1 按启用处理",
          all(bad_vals), str(bad_vals))

    # agent.json 同时保存配对码与开机自启开关：互不覆盖
    state_file = DATA_DIR / "agent.json"
    if state_file.exists():
        state_file.unlink()
    autostart.save_flag(False, state_file)
    agent_ui.save_saved_code("ABCD-1234-EF56", "random", "AA:BB:CC:DD:EE:FF")
    merged = json.loads(state_file.read_text(encoding="utf-8"))
    check("客户端 agent.json 合并写入：保存配对码不覆盖 autostart 开关，保存开关不丢失 code / code_type / mac",
          merged.get("autostart") is False and merged.get("code") == "ABCD-1234-EF56"
          and merged.get("code_type") == "random" and merged.get("mac") == "AA:BB:CC:DD:EE:FF"
          and autostart.enabled(state_file) is False,
          str(merged)[:220])
    autostart.save_flag(True, state_file)
    after_true = json.loads(state_file.read_text(encoding="utf-8"))
    check("客户端保存开机自启开关保留已保存配对码字段",
          after_true.get("autostart") is True and after_true.get("code") == "ABCD-1234-EF56"
          and after_true.get("code_type") == "random",
          str(after_true)[:220])

    with patch.object(sys, "argv", [str(ROOT / "desktop_agent.py")]):
        src_cmd = autostart.command()
    with patch.object(sys, "frozen", True, create=True), \
            patch.object(sys, "executable", r"C:\Apps\Windows AI助手-客户端.exe"):
        frozen_cmd = autostart.command()
    check("客户端开机自启启动命令：源码方式指向 desktop_agent.py + --autostart；打包方式直接运行客户端 exe + --autostart",
          autostart.AUTOSTART_ARG == "--autostart"
          and autostart.VALUE_NAME == "Windows AI助手-客户端"
          and autostart.RUN_SUBKEY == r"Software\Microsoft\Windows\CurrentVersion\Run"
          and "--autostart" in src_cmd and "desktop_agent.py" in src_cmd
          and frozen_cmd == '"C:\\Apps\\Windows AI助手-客户端.exe" --autostart',
          f"{src_cmd} / {frozen_cmd}")

    # HKCU Run 注册表读写（使用独立测试子键，避免触碰真实启动项）
    test_key = r"Software\WindowsAIAssistantTest_v3051\Run"
    os.environ["ITEXE_AUTOSTART_REG_KEY"] = test_key
    os.environ.pop("ITEXE_AUTOSTART_DISABLE", None)
    import winreg
    try:
        _cleanup_test_reg_key(winreg, test_key)
        autostart.delete_registry()  # 不存在时不应抛错
        ok_on, msg_on = autostart.apply(True)
        reg_after_on = autostart.read_registry()
        enabled_after_on = autostart.enabled()
        ok_off, msg_off = autostart.apply(False)
        reg_after_off = autostart.read_registry()
        enabled_after_off = autostart.enabled()
        check("autostart.apply 写入 / 删除 HKCU Run 启动项（值为带 --autostart 的命令）并同步 agent.json 开关",
              ok_on and reg_after_on == autostart.command() and enabled_after_on is True
              and ok_off and reg_after_off == "" and enabled_after_off is False
              and "已开启开机自启" in msg_on and "已关闭开机自启" in msg_off,
              f"on={ok_on}/{reg_after_on!r} off={ok_off}/{reg_after_off!r}")

        # sync_on_startup：默认启用 → 写入；关闭 → 清理残留；ITEXE_AUTOSTART_DISABLE=1 → 跳过
        autostart.save_flag(True)
        status_on = autostart.sync_on_startup()
        reg_synced_on = autostart.read_registry()
        autostart.save_flag(False)
        status_off = autostart.sync_on_startup()
        reg_synced_off = autostart.read_registry()
        autostart.write_registry("stale-command")
        autostart.save_flag(True)
        os.environ["ITEXE_AUTOSTART_DISABLE"] = "1"
        status_skip = autostart.sync_on_startup()
        reg_skipped = autostart.read_registry()
        os.environ.pop("ITEXE_AUTOSTART_DISABLE", None)
        check("客户端启动同步 sync_on_startup：默认启用写入并校准启动项、关闭时清理残留；ITEXE_AUTOSTART_DISABLE=1 跳过真实注册表写入",
              status_on == "enabled" and reg_synced_on == autostart.command()
              and status_off == "disabled" and reg_synced_off == ""
              and status_skip == "" and reg_skipped == "stale-command",
              f"{status_on}/{status_off}/{status_skip}/{reg_skipped!r}")
    finally:
        os.environ.pop("ITEXE_AUTOSTART_REG_KEY", None)
        os.environ.pop("ITEXE_AUTOSTART_DISABLE", None)
        _cleanup_test_reg_key(winreg, test_key)

    agent_src = (ROOT / "app" / "desktop" / "agent.py").read_text(encoding="utf-8")
    auto_src = (ROOT / "app" / "desktop" / "autostart.py").read_text(encoding="utf-8")
    help_src = (ROOT / "app" / "desktop" / "about_help.py").read_text(encoding="utf-8")
    uninstall_ps1 = (ROOT / "packaging" / "uninstall.ps1").read_text(encoding="utf-8-sig")
    native_iss = (ROOT / "packaging" / "native.iss").read_text(encoding="utf-8")
    agent_missing = missing(agent_src, (
        "from . import about_help, autostart",
        "autostart.sync_on_startup()",
        'parser.add_argument("--autostart"',
        "and not args.autostart",
        "AgentApp(root, args.port, args.code, autostart_launch=args.autostart)",
        "self.autostart_var = tk.BooleanVar(value=autostart.enabled())",
        'self.perm_tag.bind("<Double-Button-1>", self._open_client_settings_menu)',
        "def _client_settings_items(self):",
        "def _open_client_settings_menu(self, _event=None):",
        '"label": "开机自启：已开启（点击关闭）" if auto_on else "开机自启：已关闭（点击开启）"',
        "def _toggle_autostart_from_menu(self):",
        "def _toggle_autostart(self):", "ok, msg = autostart.apply(want)",
        "self._autostart_launch and self.tray is not None",
        "已开机自启：客户端在系统托盘后台运行",
        "data.update({",
    ))
    agent_removed = [anchor for anchor in ("self.trust_btn", "self.autostart_chk", 'text="开机自启"')
                     if anchor in agent_src]
    if agent_removed:
        agent_missing.append("未移除底部旧控件: " + " / ".join(agent_removed))
    auto_missing = missing(auto_src, (
        'RUN_SUBKEY = r"Software\\Microsoft\\Windows\\CurrentVersion\\Run"',
        'VALUE_NAME = "Windows AI助手-客户端"', 'AUTOSTART_ARG = "--autostart"',
        "def enabled(", "def save_flag(", "def command() -> str:", "def read_registry() -> str:",
        "def write_registry(", "def delete_registry(", "def apply(", "def sync_on_startup(",
        "if \"autostart\" not in raw or raw.get(\"autostart\") is None:",
        "return True", "winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER", "winreg.SetValueEx(",
        "ITEXE_AUTOSTART_DISABLE", "ITEXE_AUTOSTART_REG_KEY",
    ))
    check("客户端开机自启静态锚点：默认启用，右上角身份徽标双击设置菜单承载「信任管理」与「开机自启」开关（切换写注册表并持久化）、--autostart 托盘后台启动、帮助与卸载清理",
          not agent_missing and not auto_missing
          and "默认开启「开机自启」" in help_src and "客户端设置菜单" in help_src
          and "Remove-ItemProperty -LiteralPath $runKey -Name 'Windows AI助手-客户端'" in uninstall_ps1
          and "procedure CurUninstallStepChanged" in native_iss
          and "RegDeleteValue(HKCU, 'Software\\Microsoft\\Windows\\CurrentVersion\\Run', 'Windows AI助手-客户端');" in native_iss,
          f"agent={agent_missing} auto={auto_missing}")

    print("== 4. 三端数据维护弹窗布局静态锚点 ==")
    nat_dialogs = (ROOT / "windows_native" / "Dialogs.cs").read_text(encoding="utf-8-sig")
    nat_themed = (ROOT / "windows_native" / "ThemedDialogs.cs").read_text(encoding="utf-8-sig")
    reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8-sig")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    nat_missing = missing(nat_themed, (
        "private static FlowLayoutPanel DialogActionGroup(bool rightAligned, params Button[] buttons)",
        "private static FlowLayoutPanel DialogActions(params Button[] buttons)",
        "private static Panel DialogActionBar(params Button[] buttons)",
        "private static TableLayoutPanel DialogFooter(Button[] leftButtons, Button[] rightButtons)",
        "return DialogActionGroup(true, buttons);",
    )) + missing(nat_dialogs, (
        "var layout = Stack(24, 6, 232, 4, 20, 6, 104, 6, 40, 10, 40, 6, 22, 8, 40);",
        "grid.SetColumnSpan(logCard, 2);",
        "Place(layout, 12, result);",
        "Place(layout, 10, DialogActionBar(cleanTmp, cleanShots, cleanHost, cleanLogs, cleanBackups));",
        "Place(layout, 14, DialogFooter(new Button[] { openDir, auditBtn, backupsBtn }, new Button[] { savePolicy, close }));",
        'Btn("远程审计…", (s, e) => OpenAuditLog(dlg))',
    ))
    nat_absent = present(nat_dialogs, ("Place(layout, 12, DialogActions(openDir, auditBtn, savePolicy, close));",))
    check("原生（v3.0.51）：统计卡片运行日志通栏、分类清理 5 按钮放入等宽行 DialogActionBar、底栏 DialogFooter 左辅助 / 右保存与关闭",
          not nat_missing and not nat_absent, f"missing={nat_missing} present={nat_absent}")

    reg_missing = missing(reg, (
        "Require(statsGrid != null && statsGrid.GetColumnSpan(logStatCard) == 2",
        "Require(cleanRow != null && cleanBtnRow.All(b => b.Parent == cleanRow), \"分类清理按钮未放在同一行等宽容器中\");",
        '"分类清理按钮未对齐或宽度不一致: tops="',
        '"分类清理按钮行未铺满内容宽度: left="',
        '"底部左侧辅助入口（打开数据目录 / 远程审计…）未左对齐"',
        '"底部右侧保存保留策略 / 关闭未右对齐"',
        '"底部操作栏未位于分类清理按钮下方"',
        '"保存保留策略按钮未生效"',
        "maintenance-reg-probe.tmp",
        'Contains("清理完成：临时文件 1 个")',
        "PASS 运行数据维护弹窗布局（v3.0.51）",
        "PASS 运行数据维护按钮功能（v3.0.51）",
        "清理临时文件完成「预览 → 确认 → 清理完成」",
    ))
    check("原生 RegressionDialogs.cs（v3.0.51）：数据维护弹窗通栏 / 等宽按钮行 / 底栏分组对齐断言 + 保存策略 / 远程审计 / 清理临时文件端到端断言与两条 PASS 行",
          not reg_missing, str(reg_missing))

    tk_missing = missing(tk_ctrl, (
        'cell.grid(row=idx // 2, column=0, columnspan=2, sticky="nsew", padx=0, pady=(0, 5))',
        "self._maint_clean_buttons = [b_tmp, b_shot, b_host, b_log, b_backup]",
        "_clean_btn_w = (664 - 4 * 8) // 5",
        "if _clean_text_w + 16 > _clean_btn_w:",
        "width=_clean_btn_w)", "b_close.pack(side=\"right\")", "b_save.pack(side=\"right\", padx=(0, 6))",
        "self._maint_footer_left = [b_data, b_audit, b_backups_dlg]", "self._maint_footer_right = [b_save, b_close]",
        'PillButton(clean_row2, "远程审计…", command=self.open_audit_dialog',
        'PillButton(clean_row2, "保存保留策略", command=save_policy_clicked',
    ))
    tk_absent = present(tk_ctrl, ('b_save.pack(side="left", padx=(6, 0))',))
    check("Tk controller.py（v3.0.51）：运行日志卡片通栏、分类清理 5 按钮等宽一行、底栏左侧打开数据目录/远程审计… 与右侧保存保留策略/关闭",
          not tk_missing and not tk_absent, f"missing={tk_missing} present={tk_absent}")

    clean_row_html = web_index.split('class="maint-clean-row"', 1)[1].split("</div>", 1)[0] if 'class="maint-clean-row"' in web_index else ""
    maint_block = web_index.split('id="maintenanceModal"', 1)[1].split('id="connectModal"', 1)[0] if 'id="maintenanceModal"' in web_index else ""
    foot_block = maint_block.split('class="modal-foot"', 1)[1].split("</div>", 1)[0] if 'class="modal-foot"' in maint_block else ""
    foot_order = [foot_block.find(x) for x in ('id="btnOpenDataDir"', 'id="btnMaintAudit"', 'class="foot-spacer"',
                                               'id="btnSavePolicy"', 'id="btnCloseMaintenance2"')]
    web_missing = missing(web_index, (
        'class="modal maint-modal"', 'class="maint-clean-row"',
        'id="btnCleanupTmp"', 'id="btnCleanupScreenshots"', 'id="btnCleanupHostinfo"',
        'id="btnRotateLogs"', 'id="btnCleanupBackups"', 'id="btnSavePolicy"', 'id="btnCloseMaintenance2"',
        'id="btnOpenDataDir"', 'id="btnMaintAudit"',
    )) + missing(web_css, (
        ".maint-modal { width: 740px; }",
        ".maint-stat.maint-wide { grid-column: 1 / -1; }",
        ".maint-clean-row { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px;",
        "#maintenanceModal .modal-foot .foot-spacer { margin-right: auto; }",
    )) + missing(web_app, (
        "(i === rows.length - 1 ? ' maint-wide' : '')",
        "if (!$('#auditModal').classList.contains('hidden')) { closeAuditModal(); return; }",
        "if (!$('#maintenanceModal').classList.contains('hidden')) { closeMaintenance(); return; }",
        "if (!$('#settingsModal').classList.contains('hidden')) { closeSettings(); return; }",
        "$('#btnSavePolicy').addEventListener('click', saveMaintenancePolicy);",
    ))
    web_absent = present(web_index + web_css, ("maint-actions", "cfg-test-row maint-actions"))
    esc_pos = [web_app.find(x) for x in (
        "if (!$('#auditModal').classList.contains('hidden')) { closeAuditModal(); return; }",
        "if (!$('#maintenanceModal').classList.contains('hidden')) { closeMaintenance(); return; }",
        "if (!$('#settingsModal').classList.contains('hidden')) { closeSettings(); return; }",
    )]
    check("Web（v3.0.51）：弹窗加宽 740 + 统计卡片末项通栏 + 5 列等宽清理按钮行 + 底栏左侧数据目录/远程审计、右侧保存策略/关闭 + Esc 按叠加顺序关闭",
          not web_missing and not web_absent and clean_row_html.count("<button") == 5
          and all(p >= 0 for p in foot_order) and foot_order == sorted(foot_order)
          and all(p >= 0 for p in esc_pos) and esc_pos == sorted(esc_pos),
          f"missing={web_missing} present={web_absent} clean_btns={clean_row_html.count('<button')} foot={foot_order} esc={esc_pos}")
    try:
        import shutil
        shutil.rmtree(flag_dir, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass

    print("== 5. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {"Dialogs.cs": nat_dialogs, "ThemedDialogs.cs": nat_themed, "RegressionDialogs.cs": reg}
    cs_tokens = ("$" + '"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in changed_cs.items()}
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.51 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "app/desktop/autostart.py", "app/desktop/agent.py", "app/desktop/about_help.py",
        "app/desktop/controller.py", "packaging/uninstall.ps1", "packaging/native.iss",
        "web/index.html", "web/app.js", "web/styles.css",
        "windows_native/Dialogs.cs", "windows_native/ThemedDialogs.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3051_test.py", "tests/desktop_test.py", "tests/webview2_test.py", "tests/exe_test.py",
        "tests/native_regression.py",
        "tests/v3050_test.py", "tests/v3049_test.py", "tests/v3048_test.py", "tests/v3047_test.py",
        "tests/v3046_test.py", "tests/v3045_test.py", "tests/v3044_test.py", "tests/v3043_test.py",
        "tests/v3042_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.51.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.51 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.51.md")
    lf_files = [rel for rel in changed if rel not in crlf_docs + ("tools/build_native.py", "packaging/uninstall.ps1")]
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in crlf_docs:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn or raw_bn.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("tools/build_native.py")
    raw_un = (ROOT / "packaging" / "uninstall.ps1").read_bytes()
    if not raw_un.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_un or raw_un.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("packaging/uninstall.ps1")
    check("v3.0.51 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py / uninstall.ps1 BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.51 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
