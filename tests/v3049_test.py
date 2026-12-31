"""v3.0.49 回归测试：常用工具 CMD 修复 / 拖拽排序与分页 / 导出当前会话 / SSH 文件上传下载。

覆盖：
- 版本号同步（native 3.0.54 / app 1.44，保留 v3.0.48 / v1.38 等历史文档）与 README / 使用说明 / 指南发布说明；
- 常用工具：command_launch_plan 普通命令 cmd /k 独立控制台、GUI 命令隐藏 cmd /c、网址 url 模式；
  /api/quick-tools/launch 干跑与 /api/quick-tools/reorder 排序持久化 / 非法顺序校验；
  三端拖拽排序与动态分页静态锚点；
- 导出报告仅当前会话：报告记录 / 修改方案打 session_id、scope=session 过滤（含旧方案 proposal_ids 兼容）、
  新会话后过滤、HTTP 摘要与下载、三端入口；
- SSH 文件传输：build_scp_argv（-P / -r / -i / BatchMode / ProxyJump / 无密码参数）、find_scp、
  HTTP 上传（本机路径 + Web base64 + 目录递归）与下载（单文件 / 目录 ZIP / ticket 取件）、
  密码提示自动应答（错误密码快速失败）、主机指纹确认（trust_new 开关）、取消与临时目录清理、
  三端入口静态锚点；
- C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3049_test.py
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3049_"))
REMOTE_ROOT = DATA_DIR / "fake_scp_root"
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_QUICK_TOOLS_DRY_RUN"] = "1"
os.environ["ITEXE_SSH_EXE"] = str(ROOT / "tests" / "fake_ssh.py")
os.environ["ITEXE_SCP_EXE"] = str(ROOT / "tests" / "fake_scp.py")
os.environ["ITEXE_FAKE_SCP_ROOT"] = str(REMOTE_ROOT)
os.environ["ITEXE_FAKE_SCP_HOME"] = str(REMOTE_ROOT / "home")
os.environ["ITEXE_FAKE_SCP_LOG"] = str(DATA_DIR / "scp_calls.jsonl")
for _k in ("ITEXE_FAKE_SCP_PASSWORD", "ITEXE_FAKE_SCP_HOSTKEY", "ITEXE_FAKE_SCP_SLEEP", "ITEXE_FAKE_SCP_FAIL"):
    os.environ.pop(_k, None)
(REMOTE_ROOT / "home").mkdir(parents=True, exist_ok=True)

from app import fixes as fixes_mod  # noqa: E402
from app import quick_tools, report as report_mod, ssh_terminal as st, state  # noqa: E402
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
    def req(method, path, body=None, timeout=60, raw=False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                raw_bytes = resp.read()
                if raw:
                    return resp.status, raw_bytes, dict(resp.headers)
                content = raw_bytes.decode("utf-8", "replace")
                try:
                    return resp.status, json.loads(content)
                except Exception:  # noqa: BLE001
                    return resp.status, content
        except urllib.error.HTTPError as e:
            raw_bytes = e.read()
            if raw:
                return e.code, raw_bytes, dict(e.headers)
            content = raw_bytes.decode("utf-8", "replace")
            try:
                return e.code, json.loads(content)
            except Exception:  # noqa: BLE001
                return e.code, content
    return req


def main():
    global passed
    print("== 1. 版本号同步与文档 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.49.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.49 / v1.39 常用工具命令修复、排序分页、当前会话导出与 SSH 文件传输并保留 v3.0.48 / v1.38 历史记录",
          all(k in build_native for k in ("常用工具命令修复、拖拽排序与分页、导出当前会话与 SSH 文件传输（v3.0.49",
                                          "原生 v3.0.49", "桌面版 v1.39",
                                          "对话表格与代码卡片层级修复（v3.0.48", "原生 v3.0.48", "桌面版 v1.38",
                                          "弹窗比例优化、常用工具文字精简与安装目录自定义（v3.0.47"))
          and all(k in readme for k in ("v3.0.49", "Setup-3.0.49.exe", "v1.39", "常用工具 CMD 命令修复",
                                        "拖拽排序与分页", "导出报告仅当前会话", "SSH 终端文件上传与下载",
                                        "### v3.0.49 原生管理端安装版", "### v3.0.48 原生管理端安装版（历史版本",
                                        "Setup-3.0.48.exe", "v3.0.48", "v1.38", "最新版为 v3.0.49",
                                        "### v3.0.47 原生管理端安装版（历史版本", "最新版为 v3.0.48", "v3.0.46"))
          and all(k in usage_txt for k in ("v1.39 更新", "v3.0.49", "netsh wlan show interfaces", "仅当前会话",
                                            "上传", "下载", "v1.38 更新", "v3.0.48", "v1.37 更新", "v3.0.47"))
          and "Handoff 文档：Windows AI助手 v3.0.49 / v1.39" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    # ------------------------------------------------------------------ HTTP 服务
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_req(base)
    try:
        print("== 2. 常用工具：CMD 命令启动修复 ==")
        plan_console = quick_tools.command_launch_plan("netsh wlan show interfaces")
        plan_gui = quick_tools.command_launch_plan("control")
        plan_ms = quick_tools.command_launch_plan("ms-settings:display")
        plan_url = quick_tools.command_launch_plan("https://example.com/a b")
        check("command_launch_plan（v3.0.49）：普通 CMD 命令用 cmd.exe /d /s /k 独立控制台执行，不再用 start 把整条命令当文件名",
              plan_console.get("mode") == "console"
              and plan_console.get("argv") == ["cmd.exe", "/d", "/s", "/k", "netsh wlan show interfaces"]
              and str(plan_console.get("command_line") or "").endswith('/k "netsh wlan show interfaces"')
              and 'start ""' not in str(plan_console.get("command_line") or ""),
              str(plan_console))
        check("command_launch_plan（v3.0.49）：control / ms-settings: 等 GUI 命令用隐藏 cmd /c 启动，网址走 url 模式",
              plan_gui.get("mode") == "gui" and plan_gui.get("argv") == ["cmd.exe", "/d", "/s", "/c", "control"]
              and str(plan_gui.get("command_line") or "").endswith('/c "control"')
              and plan_ms.get("mode") == "gui" and (plan_ms.get("argv") or [])[-2:] == ["/c", "ms-settings:display"]
              and plan_url.get("mode") == "url" and plan_url.get("argv") == ["https://example.com/a b"],
              f"{plan_gui} {plan_ms} {plan_url}")
        tool_a = quick_tools.add_tool("查看无线", "netsh wlan show interfaces", "command")
        st_l, launch_res = req("POST", "/api/quick-tools/launch", {"id": tool_a["id"]})
        check("POST /api/quick-tools/launch 干跑（v3.0.49）：返回 launch_mode=console、command_line 为 cmd /k 原始命令、argv 不含 start",
              st_l == 200 and launch_res.get("ok") and launch_res.get("dry_run") is True
              and launch_res.get("launch_mode") == "console"
              and launch_res.get("argv") == ["cmd.exe", "/d", "/s", "/k", "netsh wlan show interfaces"]
              and str(launch_res.get("command_line") or "").endswith('/k "netsh wlan show interfaces"')
              and 'start ""' not in str(launch_res.get("command_line") or ""),
              str(launch_res))
        tool_b = quick_tools.add_tool("控制面板", "control", "command")
        st_g, launch_gui = req("POST", "/api/quick-tools/launch", {"id": tool_b["id"]})
        check("POST /api/quick-tools/launch 干跑：control 等 GUI 命令返回 launch_mode=gui 与隐藏 cmd /c 命令行",
              st_g == 200 and launch_gui.get("dry_run") is True and launch_gui.get("launch_mode") == "gui"
              and launch_gui.get("argv") == ["cmd.exe", "/d", "/s", "/c", "control"]
              and str(launch_gui.get("command_line") or "").endswith('/c "control"'),
              str(launch_gui))
        src_qt = (ROOT / "app" / "quick_tools.py").read_text(encoding="utf-8")
        check("quick_tools.launch_tool：console 模式用 command_line + CREATE_NEW_CONSOLE 启动并保留输出窗口，gui 模式用 CREATE_NO_WINDOW",
              "def command_launch_plan(target: str) -> dict:" in src_qt
              and 'createflags' not in src_qt
              and 'plan["command_line"], shell=False, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10)' in src_qt
              and 'plan["command_line"], shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)' in src_qt
              and 'os.startfile(target.strip())' in src_qt,
              "launch wiring missing")

        print("== 3. 常用工具：拖拽排序与分页（后端 / 三端） ==")
        tool_c = quick_tools.add_tool("查看IP", "ipconfig", "command")
        ids_new = [tool_c["id"], tool_a["id"], tool_b["id"]]
        st_ord, ord_res = req("POST", "/api/quick-tools/reorder", {"ids": ids_new})
        st_list, list_res = req("GET", "/api/quick-tools")
        check("POST /api/quick-tools/reorder 保存拖拽后的顺序并返回新列表",
              st_ord == 200 and ord_res.get("ok") and [t.get("id") for t in ord_res.get("tools") or []] == ids_new
              and [t["id"] for t in quick_tools.list_tools()] == ids_new
              and [t["id"] for t in (list_res.get("tools") or [])] == ids_new,
              str(ord_res)[:200])
        st_bad, bad_res = req("POST", "/api/quick-tools/reorder", {"ids": [tool_a["id"], tool_b["id"]]})
        st_bad2, bad_res2 = req("POST", "/api/quick-tools/reorder", {"ids": [tool_a["id"], tool_a["id"], tool_b["id"]]})
        check("POST /api/quick-tools/reorder 校验顺序必须与现有工具集合完全一致（缺项 / 重复均返回 400 且不改变顺序）",
              st_bad == 400 and not bad_res.get("ok") and st_bad2 == 400 and not bad_res2.get("ok")
              and [t["id"] for t in quick_tools.list_tools()] == ids_new,
              f"{st_bad} {bad_res} {st_bad2} {bad_res2}")
        for tid in ids_new:
            req("POST", "/api/quick-tools/delete", {"id": tid})
        check("清理测试用常用工具", quick_tools.list_tools() == [])

        web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        tk_tools = (ROOT / "app" / "desktop" / "quick_tools_window.py").read_text(encoding="utf-8")
        nat_tools = (ROOT / "windows_native" / "QuickTools.cs").read_text(encoding="utf-8")
        reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
        web_tools_missing = missing(web_index, (
            'id="toolsPager"', 'id="btnToolsPrev"', 'id="toolsPageNums"', 'id="btnToolsNext"',
            'id="toolsPageInput"', 'id="btnToolsPageGo"',
        ))
        web_tools_missing += missing(web_app, (
            "function toolsPageSize()", "function toolsSetPage", "quick-tools/reorder", "ResizeObserver",
            "dragstart", "dragend", "toolsState.dragId", "classList.add('dragging')",
            "classList.toggle('drag-over'", "function toolsRender()",
            "toolsDropEl.addEventListener('drop', (e) => {",
        ))
        web_tools_missing += missing(web_css, (
            ".tools-pager", ".tools-page-num", ".tools-page-jump", ".tool-card.dragging", ".tool-card.drag-over",
        ))
        check("Web 常用工具（v3.0.49）：分页栏（上一页 / 下一页 / 页码 / 跳转）、动态每页容量与 ResizeObserver、卡片拖拽排序并调用 reorder 接口",
              not web_tools_missing, "missing=" + str(web_tools_missing))
        tk_tools_missing = missing(tk_tools, (
            "_CARD_SIZE = 126", "self._page = 0", "self._page_size = 0", "self.pager",
            "def _measure_page_size(self) -> int:", "def _on_view_resize(self, _event=None):",
            "def page_step(self, delta: int):", "def jump_page(self, value=None):",
            "def reorder_tool(self, tool_id: str, to_index: int):", "quick_tools.reorder_tools(",
            "def _drag_press(self, tool_id: str, card, event):", "def _drag_release(self, event):",
            "self.refresh(go_last=True)",
        ))
        tk_tools_absent = present(tk_tools, ('return ["打开", "编辑…", "删除"]',)) if False else []
        check("Tk 常用工具（v3.0.49）：按可用宽高动态分页（上一页 / 下一页 / 页码跳转）、拖拽卡片排序并调用 quick_tools.reorder_tools 持久化",
              not tk_tools_missing and "_card_menu_labels" in tk_tools and '["打开", "编辑…", "删除"]' in tk_tools,
              "missing=" + str(tk_tools_missing))
        nat_tools_missing = missing(nat_tools, (
            "layout = Stack(46, 0, -100);", "private void BuildPager()", "private void GoPage(int target)",
            "private void JumpPage()", "private int MeasurePageSize()", "private void UpdatePager(int total, bool empty)",
            'internal async Task ReorderAsync(string id, int toIndex)', "api/quick-tools/reorder",
            "private void EnableReorderDrop(Control target)", 'DoDragDrop(new DataObject("ITEXEQuickToolId"',
            "PagerVisibleForTest", "JumpPageForTest", "SetPageSizeForTest", "PageCountForTest",
        ))
        check("原生 QuickTools.cs（v3.0.49）：动态分页 / 翻页栏（上一页 / 下一页 / 跳转）与卡片拖拽排序（ReorderAsync 调 /api/quick-tools/reorder），保留原布局与右键菜单锚点",
              not nat_tools_missing, "missing=" + str(nat_tools_missing))
        reg_tools_missing = missing(reg, (
            "toolsController.SetPageSizeForTest(1);", "toolsController.JumpPageForTest(\"2\")",
            "await toolsController.ReorderForTest(uploadedId, 0);", "PASS 常用工具分页与拖拽排序（v3.0.49）",
        ))
        check("原生 RegressionDialogs（v3.0.49）：VerifyQuickTools 新增分页 / 页码跳转 / 排序持久化断言与 PASS 行",
              not reg_tools_missing, "missing=" + str(reg_tools_missing))

        print("== 4. 导出报告：仅当前会话（本次诊断） ==")
        from datetime import datetime, timedelta
        _base_dt = datetime.now()

        def _ts(minutes_ago):
            return (_base_dt - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")

        state.reset_report()
        state.mutate_fixes(lambda fl: ([], None))
        state.reset_history()
        sid_a = state.get_session_id()
        state.add_report_entry({"kind": "user", "text": "会话A问题 SESSION-A-ONLY", "device": "本机",
                                "time": _ts(90)})
        state.add_report_entry({"kind": "assistant", "text": "会话A回答 SESSION-A-ANSWER", "device": "本机",
                                "time": _ts(89)})
        old_fix = {"id": "fix-old-sess", "title": "旧会话修改方案 OLD-FIX-ONLY", "status": "done",
                   "created_at": _ts(100), "device": "本机", "device_id": "local",
                   "session_id": "ssh-old-session-xyz", "steps": [], "rollback_status": ""}
        state.mutate_fixes(lambda fl: ([old_fix] + [f for f in fl if f.get("id") != "fix-old-sess"], None))
        state.reset_history()
        sid_b = state.get_session_id()
        check("新会话（reset_history）后 session_id 更换，报告记录与修改方案写入时自动登记当前 session_id",
              bool(sid_a) and bool(sid_b) and sid_a != sid_b
              and all(e.get("session_id") == sid_a for e in state.get_report_entries()[:2]))
        state.add_report_entry({"kind": "user", "text": "会话B问题 SESSION-B-ONLY", "device": "本机",
                                "time": _ts(30)})
        fix_b = {"id": "fix-new-sess", "title": "新会话修改方案 NEW-FIX-ONLY", "status": "pending",
                 "created_at": _ts(29), "device": "本机", "device_id": "local",
                 "session_id": sid_b, "steps": [], "rollback_status": ""}
        legacy_fix = {"id": "fix-legacy", "title": "旧格式修改方案 LEGACY-FIX-ONLY", "status": "done",
                      "created_at": _ts(28), "device": "本机", "device_id": "local",
                      "steps": [], "rollback_status": ""}
        state.add_report_entry({"kind": "check", "text": "会话B体检 SESSION-B-CHECK", "device": "本机",
                                "time": _ts(27), "proposal_ids": ["fix-legacy"],
                                "result": {"name": "会话B体检", "summary": "SESSION-B-CHECK", "score": 90,
                                           "generated_at": _ts(27), "findings": [], "evidence": []}})
        state.mutate_fixes(lambda fl: ([f for f in fl if f.get("id") not in ("fix-new-sess", "fix-legacy")]
                                       + [fix_b, legacy_fix], None))

        sum_all = report_mod.report_summary("", "")
        sum_sess = report_mod.report_summary("", "", scope="session")
        check("report.report_summary(scope='session') 只统计当前会话的记录与修改方案（旧方案按本轮 proposal_ids 归属）",
              sum_all.get("entries_total") == 4 and sum_all.get("fixes_total") == 3
              and sum_sess.get("scope") == "session" and sum_sess.get("session_id") == sid_b.lower()
              and sum_sess.get("entries_total") == 2 and sum_sess.get("fixes_total") == 2,
              f"all={sum_all} sess={sum_sess}")
        md_sess = report_mod.build_report(scope="session")
        check("report.build_report(scope='session')：报告范围标为「仅当前会话（本次诊断）」，只含会话 B 的记录与方案，不含会话 A / 旧会话内容",
              "报告范围：仅当前会话（本次诊断）" in md_sess
              and "SESSION-B-ONLY" in md_sess and "SESSION-B-CHECK" in md_sess
              and "NEW-FIX-ONLY" in md_sess and "LEGACY-FIX-ONLY" in md_sess
              and "SESSION-A-ONLY" not in md_sess and "SESSION-A-ANSWER" not in md_sess
              and "OLD-FIX-ONLY" not in md_sess,
              md_sess[:400])
        md_all = report_mod.build_report(scope="all")
        check("report.build_report(scope='all')：累计报告仍包含所有会话记录与修改方案",
              "SESSION-A-ONLY" in md_all and "SESSION-B-ONLY" in md_all and "OLD-FIX-ONLY" in md_all
              and "NEW-FIX-ONLY" in md_all, md_all[:300])

        st_rs, rs_res = req("GET", "/api/report/summary?scope=session")
        st_rmd, rmd_bytes, _rmd_headers = req("GET", "/api/report?scope=session&download=1", raw=True)
        rmd_text = rmd_bytes.decode("utf-8", "replace") if isinstance(rmd_bytes, bytes) else ""
        check("HTTP：GET /api/report/summary?scope=session 与 GET /api/report?scope=session 只返回当前会话数据与 Markdown",
              st_rs == 200 and rs_res.get("ok") and rs_res.get("scope") == "session"
              and rs_res.get("entries_total") == 2 and rs_res.get("fixes_total") == 2
              and st_rmd == 200 and "报告范围：仅当前会话（本次诊断）" in rmd_text
              and "SESSION-B-ONLY" in rmd_text and "SESSION-A-ONLY" not in rmd_text,
              f"{st_rs} {rs_res} md={rmd_text[:200]}")

        state.reset_history()
        sum_empty = report_mod.report_summary("", "", scope="session")
        md_empty = report_mod.build_report(scope="session")
        check("再次新会话后当前会话为空：session 摘要为 0 且报告给出「当前会话暂无排查记录与修改方案」空状态",
              sum_empty.get("entries_total") == 0 and sum_empty.get("fixes_total") == 0
              and "当前会话暂无排查记录与修改方案" in md_empty and "SESSION-B-ONLY" not in md_empty,
              f"{sum_empty} {md_empty[:200]}")

        web_report_missing = missing(web_index, ('id="reportSession"', ">导出当前会话</button>",
                                                 "「导出当前会话」只包含本次诊断（自上次「新会话」以来）的记录"))
        web_report_missing += missing(web_app, (
            "$('#reportSession').addEventListener('click', () => downloadReport('session'));",
            "scope=session", "AI诊断_", "function reportExportFilename",
            "当前会话（本次诊断）",
        ))
        tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
        tk_report_missing = missing(tk_ctrl, (
            'PillButton(outer, "导出当前会话（本次诊断）", command=lambda: choose("session")',
            'if scope not in ("current", "all", "session"):',
            'report.report_summary(since, "", scope="session")',
            'report.session_export_filename(host_name, ip_addr)',
        ))
        nat_dialogs = (ROOT / "windows_native" / "Dialogs.cs").read_text(encoding="utf-8")
        nat_report_missing = missing(nat_dialogs, (
            'var sessionButton = Btn("导出当前会话", null, true);',
            'SaveReport("session", since)', 'OptionCard(null, "当前会话排障报告"',
            "仅包含本次诊断（自上次「新会话」以来）的排查记录与修改方案",
            'api/report/summary?scope=session&since=',
        ))
        nat_ops = (ROOT / "windows_native" / "Operations.cs").read_text(encoding="utf-8")
        nat_report_missing += missing(nat_ops, (
            'string fileName;',
            'if (scope == "session") fileName = SessionReportFileName();',
            'string tag = scope == "current" ? "当前设备_" : "全部设备_";',
            '"排障报告_" + tag',
            '"AI诊断_" + SafeReportPart(hostName, "本机")',
        ))
        host_cs = (ROOT / "windows_host" / "Program.cs").read_text(encoding="utf-8")
        host_report_missing = missing(host_cs, (
            'if (scope != "current" && scope != "session") scope = "all";',
            'api/report/filename?scope=session&device_id=',
            'string tag = scope == "current" ? "当前设备_" : "全部设备_";',
        ))
        reg_report_missing = missing(reg, (
            "Descendants(f).OfType<OptionView>().Count() == 3",
            'FindDialogButton(f, "导出当前会话");',
            "导出报告弹窗缺少当前会话（本次诊断）说明",
            "PASS 导出报告当前会话（v3.0.49）",
        ))
        check("报告当前会话（三端 + 宿主）：Web #reportSession / downloadReport('session') / 摘要 scope=session，Tk 三个导出范围，原生第三张选项卡片与文件名标签，WebView2 宿主透传 session",
              not web_report_missing and not tk_report_missing and not nat_report_missing
              and not host_report_missing and not reg_report_missing,
              f"web={web_report_missing} tk={tk_report_missing} nat={nat_report_missing} host={host_report_missing} reg={reg_report_missing}")

        print("== 5. SSH 终端：文件上传 / 下载 ==")
        argv_pw = st.build_scp_argv(host="10.0.0.5", port=2222, user="demo", auth="password", trust_new=True,
                                    proxy_jump="jump@10.0.0.1", sources=[r"C:\tmp\a b.txt"],
                                    target="demo@10.0.0.5:/tmp", recursive=True)
        check("build_scp_argv（v3.0.49）：端口使用 -P、递归使用 -r、密码认证不启用 BatchMode、代理通过 -o ProxyJump 传入、无密码参数",
              str(argv_pw[0]).lower().endswith(("scp.exe", "scp", "fake_scp.py"))
              and "-P" in argv_pw and argv_pw[argv_pw.index("-P") + 1] == "2222"
              and "-r" in argv_pw and "ProxyJump=jump@10.0.0.1" in argv_pw
              and "StrictHostKeyChecking=accept-new" in argv_pw
              and "PubkeyAuthentication=no" in argv_pw
              and "BatchMode=yes" not in argv_pw
              and r"C:\tmp\a b.txt" in argv_pw and argv_pw[-1] == "demo@10.0.0.5:/tmp"
              and "pw123" not in " ".join(str(x) for x in argv_pw),
              str(argv_pw))
        key_file = DATA_DIR / "id_test_key"
        key_file.write_text("dummy-key", encoding="utf-8")
        argv_key = st.build_scp_argv(host="10.0.0.5", port=22, user="", auth="key", key_path=str(key_file),
                                     trust_new=False, sources=["/a"], target="10.0.0.5:/b", scp_exe=st.find_scp())
        check("build_scp_argv（v3.0.49）：密钥认证附带 -i / IdentitiesOnly=yes / BatchMode=yes，trust_new=False 用 StrictHostKeyChecking=ask，端口 22 不附加 -P",
              "-i" in argv_key and argv_key[argv_key.index("-i") + 1] == str(key_file)
              and "IdentitiesOnly=yes" in argv_key and "BatchMode=yes" in argv_key
              and "StrictHostKeyChecking=ask" in argv_key and "-P" not in argv_key,
              str(argv_key))
        check("find_scp（v3.0.49）：优先读取 ITEXE_SCP_EXE 覆盖并定位 scp.exe",
              str(st.find_scp()) == str(ROOT / "tests" / "fake_scp.py"), st.find_scp())

        def set_scp_env(**kw):
            for k in ("ITEXE_FAKE_SCP_PASSWORD", "ITEXE_FAKE_SCP_HOSTKEY", "ITEXE_FAKE_SCP_SLEEP", "ITEXE_FAKE_SCP_FAIL"):
                os.environ.pop(k, None)
            for k, v in kw.items():
                if v is not None:
                    os.environ[k] = str(v)

        def wait_transfer(tid, timeout=25):
            deadline = time.time() + timeout
            last = {}
            while time.time() < deadline:
                try:
                    code, tr = req("GET", "/api/ssh/transfer/status?id=" + urllib.parse.quote(tid))
                except Exception:  # noqa: BLE001
                    return last
                if code != 200 or not isinstance(tr, dict) or not tr.get("ok"):
                    return last
                last = tr.get("transfer") or {}
                if last.get("state") != "running":
                    return last
                time.sleep(0.12)
            return last

        st_open, open_res = req("POST", "/api/ssh/open", {
            "host": "10.9.8.7", "user": "demo", "password": "pw123", "auth": "password", "trust_new": True})
        sid_main = ((open_res.get("session") or {}).get("id") or "") if isinstance(open_res, dict) else ""
        check("HTTP：/api/ssh/open 建立测试 SSH 会话（fake ssh）", st_open == 200 and bool(sid_main), str(open_res)[:200])

        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123")
        local_dir = DATA_DIR / "local_upload"
        local_dir.mkdir(parents=True, exist_ok=True)
        local_file = local_dir / "hello world.txt"
        local_file.write_text("upload-content-中文", encoding="utf-8")
        st_up, up_res = req("POST", "/api/ssh/upload", {"id": sid_main, "paths": [str(local_file)], "remote_dir": "/upload"})
        up_tid = ((up_res.get("transfer") or {}).get("id") or "") if isinstance(up_res, dict) else ""
        up_info = wait_transfer(up_tid) if up_tid else {}
        remote_file = REMOTE_ROOT / "upload" / "hello world.txt"
        check("POST /api/ssh/upload（paths）：经 scp 上传本地文件到主机指定目录，密码提示自动应答成功",
              st_up == 200 and up_res.get("ok") and up_info.get("state") == "done"
              and remote_file.is_file() and remote_file.read_text(encoding="utf-8") == "upload-content-中文"
              and "已上传" in str(up_info.get("message") or ""),
              f"{st_up} {up_res} {up_info}")
        scp_log_file = DATA_DIR / "scp_calls.jsonl"
        scp_calls = ([json.loads(ln) for ln in scp_log_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
                     if scp_log_file.exists() else [])
        first_call = scp_calls[0] if scp_calls else {}
        check("scp 调用日志（v3.0.49）：密码仅通过交互提示应答，不出现在命令行参数中；沿用会话认证与 StrictHostKeyChecking 设置",
              bool(first_call) and "pw123" not in " ".join(first_call.get("argv") or [])
              and "StrictHostKeyChecking=accept-new" in (first_call.get("options") or [])
              and "PubkeyAuthentication=no" in (first_call.get("options") or [])
              and "BatchMode=yes" not in (first_call.get("options") or []),
              str(first_call))

        web_content = "web-base64-上传内容".encode("utf-8")
        data_url = "data:text/plain;base64," + base64.b64encode(web_content).decode("ascii")
        st_wup, wup_res = req("POST", "/api/ssh/upload", {
            "id": sid_main, "remote_dir": "/webup", "files": [{"name": "web file.txt", "data": data_url}]})
        wup_tid = ((wup_res.get("transfer") or {}).get("id") or "") if isinstance(wup_res, dict) else ""
        wup_info = wait_transfer(wup_tid) if wup_tid else {}
        time.sleep(0.3)
        web_remote = REMOTE_ROOT / "webup" / "web file.txt"
        transfers_dir = DATA_DIR / "ssh_transfers"
        leftover_stage = [p.name for p in transfers_dir.glob("stage-*")] if transfers_dir.exists() else []
        check("POST /api/ssh/upload（files）：Web 端 base64 上传落盘暂存后上传到主机，完成后清理暂存目录",
              st_wup == 200 and wup_info.get("state") == "done"
              and web_remote.is_file() and web_remote.read_bytes() == web_content
              and not leftover_stage,
              f"{st_wup} {wup_res} {wup_info} stage={leftover_stage}")

        up_dir = DATA_DIR / "local_dir_up" / "folderA"
        (up_dir / "sub").mkdir(parents=True, exist_ok=True)
        (up_dir / "a.txt").write_text("dir-a", encoding="utf-8")
        (up_dir / "sub" / "b.txt").write_text("dir-b", encoding="utf-8")
        st_dup, dup_res = req("POST", "/api/ssh/upload", {"id": sid_main, "paths": [str(up_dir)], "remote_dir": "/dirup"})
        dup_tid = ((dup_res.get("transfer") or {}).get("id") or "") if isinstance(dup_res, dict) else ""
        dup_info = wait_transfer(dup_tid) if dup_tid else {}
        check("POST /api/ssh/upload（目录）：自动附加 scp -r 递归上传目录及其子文件",
              st_dup == 200 and dup_info.get("state") == "done"
              and (REMOTE_ROOT / "dirup" / "folderA" / "a.txt").read_text(encoding="utf-8") == "dir-a"
              and (REMOTE_ROOT / "dirup" / "folderA" / "sub" / "b.txt").read_text(encoding="utf-8") == "dir-b",
              f"{st_dup} {dup_res} {dup_info}")

        st_dl, dl_res = req("POST", "/api/ssh/download", {"id": sid_main, "remote_path": "/upload/hello world.txt"})
        dl_tid = ((dl_res.get("transfer") or {}).get("id") or "") if isinstance(dl_res, dict) else ""
        dl_info = wait_transfer(dl_tid) if dl_tid else {}
        st_file, file_bytes, file_headers = req(
            "GET", "/api/ssh/transfer/file?id=" + urllib.parse.quote(dl_tid) + "&name=" + urllib.parse.quote("hello world.txt"),
            raw=True)
        cd = ""
        for k, v in (file_headers or {}).items():
            if str(k).lower() == "content-disposition":
                cd = str(v)
        dl_before = sorted(p.name for p in transfers_dir.glob("dl-*")) if transfers_dir.exists() else []
        st_rel, rel_res = req("POST", "/api/ssh/transfer/release", {"id": dl_tid})
        time.sleep(0.2)
        dl_after = sorted(p.name for p in transfers_dir.glob("dl-*")) if transfers_dir.exists() else []
        check("POST /api/ssh/download + GET /api/ssh/transfer/file：下载主机文件到临时目录并经 ticket 下发（带文件名、内容一致），release 清理临时目录",
              st_dl == 200 and dl_info.get("state") == "done" and len(dl_info.get("files") or []) == 1
              and st_file == 200 and file_bytes == "upload-content-中文".encode("utf-8")
              and "filename*=UTF-8''" in cd and urllib.parse.quote("hello world.txt") in cd
              and st_rel == 200 and rel_res.get("ok") and bool(dl_before) and not dl_after,
              f"{st_dl} {dl_res} {dl_info} {st_file} cd={cd!r} before={dl_before} after={dl_after}")

        st_dd, dd_res = req("POST", "/api/ssh/download", {"id": sid_main, "remote_path": "/dirup/folderA"})
        dd_tid = ((dd_res.get("transfer") or {}).get("id") or "") if isinstance(dd_res, dict) else ""
        dd_info = wait_transfer(dd_tid) if dd_tid else {}
        names = sorted(str(f.get("name")) for f in (dd_info.get("files") or []))
        st_no_name, noname_res = req("GET", "/api/ssh/transfer/file?id=" + urllib.parse.quote(dd_tid))
        st_arc, arc_bytes, arc_headers = req("GET", "/api/ssh/transfer/archive?id=" + urllib.parse.quote(dd_tid), raw=True)
        zip_names = []
        if st_arc == 200:
            try:
                with zipfile.ZipFile(io.BytesIO(arc_bytes)) as zf:
                    zip_names = sorted(zf.namelist())
            except Exception:  # noqa: BLE001
                zip_names = []
        check("下载目录：多文件经 transfer/archive 打包为 ZIP（保留相对路径），未指定 name 的单文件接口返回 400",
              st_dd == 200 and dd_info.get("state") == "done" and names == ["folderA/a.txt", "folderA/sub/b.txt"]
              and st_no_name == 400 and not (noname_res or {}).get("ok")
              and st_arc == 200 and zip_names == ["folderA/a.txt", "folderA/sub/b.txt"],
              f"{dd_info} noname={st_no_name}:{noname_res} arc={st_arc}:{zip_names}")
        req("POST", "/api/ssh/transfer/release", {"id": dd_tid})

        st_miss, miss_res = req("POST", "/api/ssh/download", {"id": sid_main, "remote_path": "/no/such/file.bin"})
        miss_tid = ((miss_res.get("transfer") or {}).get("id") or "") if isinstance(miss_res, dict) else ""
        miss_info = wait_transfer(miss_tid) if miss_tid else {}
        check("下载不存在的远端路径：传输状态为 error 并带可读错误信息",
              st_miss == 200 and miss_info.get("state") == "error"
              and "No such file" in str(miss_info.get("error") or ""),
              f"{miss_res} {miss_info}")
        req("POST", "/api/ssh/transfer/release", {"id": miss_tid})

        st_nosid, nosid_res = req("POST", "/api/ssh/upload", {"remote_dir": "/x", "paths": [str(local_file)]})
        st_nopath, nopath_res = req("POST", "/api/ssh/upload", {"id": sid_main, "remote_dir": "/x", "paths": []})
        st_badid, badid_res = req("POST", "/api/ssh/upload", {"id": "ssh-missing", "remote_dir": "/x", "paths": [str(local_file)]})
        st_noremote, noremote_res = req("POST", "/api/ssh/download", {"id": sid_main, "remote_path": "  "})
        check("SSH 上传 / 下载接口参数校验：缺少会话 / 未选择文件 / 会话不存在 / 远端路径为空均返回 400 且带错误说明",
              st_nosid == 400 and st_nopath == 400 and st_badid == 400 and st_noremote == 400
              and all(not (r or {}).get("ok") and (r or {}).get("error")
                      for r in (nosid_res, nopath_res, badid_res, noremote_res)),
              f"{st_nosid} {st_nopath} {st_badid} {st_noremote}")

        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="different-pw")
        st_wp, wp_res = req("POST", "/api/ssh/upload", {"id": sid_main, "paths": [str(local_file)], "remote_dir": "/wrongpw"})
        wp_tid = ((wp_res.get("transfer") or {}).get("id") or "") if isinstance(wp_res, dict) else ""
        wp_info = wait_transfer(wp_tid) if wp_tid else {}
        check("scp 密码认证失败：自动应答一次后识别 Permission denied 并快速以 error 结束（不挂起）",
              wp_info.get("state") == "error"
              and ("Permission denied" in str(wp_info.get("error") or "")
                   or "密码认证失败" in str(wp_info.get("error") or "")),
              str(wp_info))
        req("POST", "/api/ssh/transfer/release", {"id": wp_tid})

        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123", ITEXE_FAKE_SCP_HOSTKEY="1")
        st_hk, hk_res = req("POST", "/api/ssh/upload", {"id": sid_main, "paths": [str(local_file)], "remote_dir": "/hostkey"})
        hk_tid = ((hk_res.get("transfer") or {}).get("id") or "") if isinstance(hk_res, dict) else ""
        hk_info = wait_transfer(hk_tid) if hk_tid else {}
        check("scp 首次主机指纹确认：trust_new=True 时自动回应 yes 并完成上传",
              hk_info.get("state") == "done" and (REMOTE_ROOT / "hostkey" / "hello world.txt").is_file(),
              str(hk_info))
        req("POST", "/api/ssh/transfer/release", {"id": hk_tid})

        st_open2, open_res2 = req("POST", "/api/ssh/open", {
            "host": "10.9.8.8", "user": "demo", "password": "pw123", "auth": "password", "trust_new": False})
        sid2 = ((open_res2.get("session") or {}).get("id") or "") if isinstance(open_res2, dict) else ""
        st_hk2, hk2_res = req("POST", "/api/ssh/upload", {"id": sid2, "paths": [str(local_file)], "remote_dir": "/hostkey2"})
        hk2_tid = ((hk2_res.get("transfer") or {}).get("id") or "") if isinstance(hk2_res, dict) else ""
        hk2_info = wait_transfer(hk2_tid) if hk2_tid else {}
        check("scp 未知主机指纹且 trust_new=False：不自动确认，快速以 error 结束并提示先确认主机指纹",
              st_open2 == 200 and hk2_info.get("state") == "error"
              and "主机指纹" in str(hk2_info.get("error") or ""),
              f"{hk2_res} {hk2_info}")
        req("POST", "/api/ssh/transfer/release", {"id": hk2_tid})
        req("POST", "/api/ssh/close", {"id": sid2})

        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123", ITEXE_FAKE_SCP_SLEEP="20")
        st_cn, cn_res = req("POST", "/api/ssh/download", {"id": sid_main, "remote_path": "/upload/hello world.txt"})
        cn_tid = ((cn_res.get("transfer") or {}).get("id") or "") if isinstance(cn_res, dict) else ""
        wait_running = False
        for _ in range(50):
            _sc, _sr = req("GET", "/api/ssh/transfer/status?id=" + urllib.parse.quote(cn_tid))
            if str(((_sr.get("transfer") or {}) if isinstance(_sr, dict) else {}).get("state") or "") == "running":
                wait_running = True
                break
            time.sleep(0.05)
        st_can, can_res = req("POST", "/api/ssh/transfer/cancel", {"id": cn_tid})
        cn_info = (can_res.get("transfer") or {}) if isinstance(can_res, dict) else {}
        cn_before = sorted(p.name for p in transfers_dir.glob("dl-*")) if transfers_dir.exists() else []
        st_rel2, _rel2_res = req("POST", "/api/ssh/transfer/release", {"id": cn_tid})
        time.sleep(0.35)
        cn_after = sorted(p.name for p in transfers_dir.glob("dl-*")) if transfers_dir.exists() else []
        check("POST /api/ssh/transfer/cancel 可取消进行中的传输（状态 cancelled），release 清理未完成的下载临时目录",
              wait_running and st_can == 200 and cn_info.get("state") == "cancelled" and st_rel2 == 200
              and bool(cn_before) and not cn_after,
              f"running={wait_running} can={st_can} {cn_info} before={cn_before} after={cn_after}")
        set_scp_env()

        st_can_bad, can_bad = req("POST", "/api/ssh/transfer/cancel", {"id": "xfer-missing"})
        st_rel_bad, rel_bad = req("POST", "/api/ssh/transfer/release", {"id": "xfer-missing"})
        check("取消不存在的传输返回 404，释放不存在的任务返回 ok（幂等）",
              st_can_bad == 404 and not can_bad.get("ok") and st_rel_bad == 200 and rel_bad.get("ok"),
              f"{st_can_bad} {can_bad} {st_rel_bad} {rel_bad}")
        req("POST", "/api/ssh/close", {"id": sid_main})

        server_src = (ROOT / "server.py").read_text(encoding="utf-8")
        ssh_src = (ROOT / "app" / "ssh_terminal.py").read_text(encoding="utf-8")
        tk_ssh = (ROOT / "app" / "desktop" / "ssh_terminal.py").read_text(encoding="utf-8")
        nat_ssh = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8")
        srv_missing = missing(server_src, (
            'path == "/api/ssh/upload"', 'path == "/api/ssh/download"',
            'path == "/api/ssh/transfer/status"', 'path == "/api/ssh/transfer/file"',
            'path == "/api/ssh/transfer/archive"', 'path == "/api/ssh/transfer/cancel"',
            'path == "/api/ssh/transfer/release"', "def _api_ssh_upload(self)",
            "def _api_ssh_download(self)", "def _api_ssh_transfer_file(self, qs: dict)",
            "def _api_ssh_transfer_archive(self, qs: dict)", "SSH_UPLOAD_MAX_BYTES",
        ))
        ssh_missing = missing(ssh_src, (
            "def find_scp() -> str:", "def build_scp_argv(", "class SshTransfer:",
            "def start_upload(", "def start_download(", "def cancel_transfer(", "def resolve_transfer_file(",
            "def transfer_archive(", "def release_transfer(",
            'args += ["-P", str(port)]', "BatchMode=yes", "CREATE_NEW_CONSOLE" if False else "scp.exe",
            "主机指纹尚未确认", "_PASSWORD_PROMPT_RE",
        ))
        check("SSH 文件传输后端与接口（v3.0.49）：find_scp / build_scp_argv（-P / BatchMode / 提示自动应答）/ SshTransfer 任务注册与取消 / 上传下载及取件路由",
              not srv_missing and not ssh_missing, f"srv={srv_missing} ssh={ssh_missing}")

        tk_ssh_missing = missing(tk_ssh, (
            '("下载", self._download_file,', '("上传", self._upload_files,',
            "def _upload_files(self):", "def _download_file(self):",
            'def _start_upload_paths(self, paths, remote_dir: str = "."):',
            "def _start_download_path(self, remote_path: str):",
            "ssh.start_upload(sess.id, paths, rdir)", "ssh.start_download(sess.id, rpath)",
            "def download_files_to(self, tid: str, folder: str):",
            '"上传文件到主机…"', '"从主机下载文件…"',
        ))
        nat_ssh_missing = missing(nat_ssh, (
            'var uploadBtn = (RoundedButton)Btn("上传", null);',
            'var downloadBtn = (RoundedButton)Btn("下载", null);',
            "internal async Task UploadDialogAsync()",
            "internal async Task<Dictionary<string, object>> StartUploadAsync(string[] paths, string remoteDir)",
            "internal async Task DownloadDialogAsync()",
            "internal async Task<string> StartDownloadAsync(string remotePath)",
            '"api/ssh/upload"', '"api/ssh/download"', '"api/ssh/transfer/status?id="',
            '"api/ssh/transfer/file?id="', '"api/ssh/transfer/archive?id="', '"api/ssh/transfer/release"',
            "上传文件到主机…", "从主机下载文件…",
        ))
        web_ssh_missing = missing(web_index, ('id="btnSshUpload"', 'id="btnSshDownload"', 'id="sshUploadInput"', 'id="i-upload"'))
        web_ssh_missing += missing(web_app, (
            "function sshPickUpload()", "async function sshUploadPicked(input)",
            "async function sshWaitTransfer(tid, direction)", "async function sshPickDownload()",
            "const SSH_UPLOAD_MAX_BYTES = 20 * 1024 * 1024;",
            "api('/api/ssh/upload'", "api('/api/ssh/download'",
            "/api/ssh/transfer/status?id=", "/api/ssh/transfer/file?id=", "/api/ssh/transfer/archive?id=",
            "/api/ssh/transfer/release", "上传文件到主机…", "从主机下载文件…",
            "$('#btnSshUpload').addEventListener('click', sshPickUpload);",
            "$('#btnSshDownload').addEventListener('click', sshPickDownload);",
        ))
        reg_ssh_missing = missing(reg, (
            'foreach (string need in new[] { "主机管理", "设置", "导出", "清屏", "上传", "下载", "重连", "断开" })',
            "SSH 终端右键菜单缺少文件传输入口",
        ))
        check("SSH 文件传输三端入口：Tk 工具栏 / 右键菜单与进程内上传下载，原生工具栏 / 右键菜单 / 异步传输轮询与保存，Web 按钮 / 文件选择 / base64 上传与 blob 下载，原生回归断言",
              not tk_ssh_missing and not nat_ssh_missing and not web_ssh_missing and not reg_ssh_missing,
              f"tk={tk_ssh_missing} nat={nat_ssh_missing} web={web_ssh_missing} reg={reg_ssh_missing}")
    finally:
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:  # noqa: BLE001
            pass
        try:
            st.close_all_sessions()
        except Exception:  # noqa: BLE001
            pass

    print("== 6. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {
        "QuickTools.cs": nat_tools,
        "Dialogs.cs": nat_dialogs,
        "Operations.cs": nat_ops,
        "SshTerminal.cs": nat_ssh,
        "RegressionDialogs.cs": reg,
        "Program.cs": host_cs,
    }
    cs_tokens = ("$" + '"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in changed_cs.items()}
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.49 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "app/quick_tools.py", "app/state.py", "app/fixes.py", "app/report.py", "app/ssh_terminal.py", "server.py",
        "app/desktop/quick_tools_window.py", "app/desktop/controller.py", "app/desktop/ssh_terminal.py",
        "app/desktop/theme.py", "web/index.html", "web/app.js", "web/styles.css",
        "windows_host/Program.cs", "windows_native/QuickTools.cs", "windows_native/Dialogs.cs",
        "windows_native/Operations.cs", "windows_native/SshTerminal.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3049_test.py", "tests/fake_scp.py", "tests/desktop_test.py", "tests/webview2_test.py",
        "tests/v3048_test.py", "tests/v3047_test.py", "tests/v3046_test.py", "tests/v3045_test.py",
        "tests/v3044_test.py", "tests/v3043_test.py", "tests/v3042_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.49.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.49 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.49.md")
    lf_files = [rel for rel in changed if rel not in crlf_docs + ("tools/build_native.py",)]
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
    check("v3.0.49 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.49 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
