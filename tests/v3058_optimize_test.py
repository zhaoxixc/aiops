"""v3.0.58 第 1/3/4/5/7 项优化回归：传输加密 UI / 数据备份 UI / 审计锚点 / SQLite / 笔记草稿与全局搜索 / 视觉回归。

覆盖：
- 全局搜索聚合 app/search.py：笔记 / 设备 / 操作记录 / 常用工具分组、多关键词 AND、空查询、limit；
- 笔记草稿 app/notes.py：save_draft / get_draft / discard_draft、与磁盘一致自动清除、保存笔记清除草稿、
  重命名笔记 / 删除笔记迁移 / 清理草稿、路径校验；
- 设备传输加密标记 devices.transport_label / device_matches；
- HTTP：/api/search、/api/notes/draft（GET/POST）、/api/notes/draft/discard、/api/remote/security（GET/POST）、
  /api/remote/audit/anchor（POST）；
- 三端 UI 静态锚点：原生（数据备份弹窗 / 审计锚点 / 允许回退 v2 / 设备 transport / 命令面板 Ctrl+K /
  笔记草稿恢复 / 托盘通知 / 多显示器与缩放适配）、Web、Tk；
- 视觉回归工具 tools/visual_regression.py：相同 / 容忍噪声 / 明显差异 / 尺寸不一致 / 缺失 / 更新基线 / CLI；
- C# 5 语法约束 / 禁用词 / 编码 / 版本号保持 3.0.58 与 1.48。

用法: python tests/v3058_optimize_test.py
"""
from __future__ import annotations

import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_optimize_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ.pop("ITEXE_REMOTE_REQUIRE_V3", None)

from PIL import Image, ImageDraw  # noqa: E402

from app import audit, devices, fixes, notes, quick_tools, remote, search, state, util  # noqa: E402
import server  # noqa: E402
import visual_regression  # noqa: E402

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


def _http_call(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read().decode("utf-8", "replace")
    conn.close()
    return resp.status, raw


def test_search():
    print("== 1. 全局搜索聚合 app/search.py ==")
    notes.create_folder("", "故障排查")
    note = notes.create_note("故障排查", "网络诊断笔记", ".md", "排查 DNS 与网关 连通性")
    note_path = note["path"]
    stamp = util.now_str()
    state.save_fixes([
        {"id": "f-search-1", "title": "重启网络适配器", "problem": "网关超时", "solution": "重置网络适配器并刷新 DNS",
         "status": "done", "created_at": stamp, "finished_at": stamp, "device_name": "本机"},
        {"id": "f-search-2", "title": "清理临时目录", "problem": "磁盘空间不足", "solution": "删除临时文件",
         "status": "skipped", "created_at": stamp, "finished_at": stamp},
    ])
    tool = quick_tools.add_tool("网络诊断命令", "ipconfig /all && ping 127.0.0.1", kind="command")
    fake_device = {
        "id": "dev-search-1", "name": "财务部网络专机", "host": "10.8.8.9", "port": 18765,
        "hostname": "FIN-PC", "os": "Windows 11", "user": "finance", "group_name": "财务组",
        "online": True, "transport": "v4",
    }
    orig_list = devices.list_devices
    devices.list_devices = lambda ping=False: [fake_device]
    try:
        r = search.search_all("网络")
        groups = {g["kind"]: g for g in r.get("groups") or []}
        check("search_all 返回 4 个分组（笔记 / 设备 / 操作记录 / 常用工具）且带总数",
              r.get("ok") and [g["kind"] for g in r.get("groups") or []] == ["note", "device", "fix", "tool"]
              and r.get("total", 0) >= 4 and all("label" in g for g in r.get("groups") or []), str(r)[:200])
        check("笔记分组命中标题 / 路径",
              any(it.get("kind") == "note" and it.get("path") == note_path for it in groups["note"]["items"]),
              str(groups.get("note"))[:200])
        check("设备分组命中名称并带在线状态与传输加密标记",
              any(it.get("id") == "dev-search-1" and "在线" in it.get("subtitle", "") and "加密 v4" in it.get("subtitle", "")
                  for it in groups["device"]["items"]), str(groups.get("device"))[:200])
        check("操作记录分组命中标题 / 故障说明并带状态文案",
              groups["fix"]["total"] == 1 and groups["fix"]["items"][0]["id"] == "f-search-1"
              and "已执行成功" in groups["fix"]["items"][0]["subtitle"], str(groups.get("fix"))[:200])
        check("常用工具分组命中名称",
              groups["tool"]["total"] == 1 and groups["tool"]["items"][0]["id"] == tool["id"], str(groups.get("tool"))[:200])
        r_and = search.search_all("网络 财务")
        check("多关键词按 AND 命中（笔记 / 设备 / 操作记录 / 工具中仅设备同时含两个词）",
              r_and.get("total") == 1 and r_and["groups"][1]["items"][0]["id"] == "dev-search-1", str(r_and)[:220])
        r_empty = search.search_all("   ")
        check("空查询返回空分组且 total=0",
              r_empty.get("ok") is True and r_empty.get("total") == 0 and r_empty.get("groups") == [], str(r_empty))
        r_limit = search.search_all("网络", limit=1)
        check("limit 限制每个分组返回条数",
              all(len(g["items"]) <= 1 for g in r_limit.get("groups") or []), str(r_limit)[:200])
        r_miss = search.search_all("绝对不会命中的关键词xyz")
        check("无命中时分组仍在但 items 为空且 total=0",
              r_miss.get("total") == 0 and len(r_miss.get("groups") or []) == 4
              and all(g["items"] == [] for g in r_miss["groups"]), str(r_miss)[:200])
    finally:
        devices.list_devices = orig_list
    check("devices.transport_label 返回加密 v4 / v3 / 未加密 v2 / 空",
          devices.transport_label("v4") == "加密 v4" and devices.transport_label("v3") == "加密 v3"
          and devices.transport_label("v2") == "未加密 v2" and devices.transport_label("") == ""
          and devices.transport_label("unknown") == "")
    check("devices.device_matches 支持按传输加密状态与 transport 搜索",
          devices.device_matches(fake_device, "加密 v4") and devices.device_matches(fake_device, "v4")
          and not devices.device_matches(fake_device, "未加密"))
    san = devices.sanitize({"id": "x", "host": "1.2.3.4", "port": 1, "transport": "V4"})
    san_bad = devices.sanitize({"id": "y", "host": "1.2.3.4", "port": 1, "transport": "evil"})
    check("devices.sanitize 仅保留合法 transport（v4/v3/v2）",
          san.get("transport") == "v4" and san_bad.get("transport") == "")


def test_note_drafts():
    print("== 2. 笔记草稿（自动保存 / 草稿恢复） ==")
    notes.create_folder("", "草稿测试")
    note = notes.create_note("草稿测试", "长文笔记", ".md", "磁盘正文第一版")
    rel = note["path"]
    d0 = notes.get_draft(rel)
    check("初始没有草稿", d0.get("ok") and d0.get("draft") is None, str(d0))
    saved = notes.save_draft(rel, "草稿内容第二版")
    check("save_draft 写入草稿并返回更新时间",
          saved.get("ok") and saved.get("cleared") is False and saved["draft"]["content"] == "草稿内容第二版"
          and bool(saved["draft"]["updated_at"]), str(saved))
    got = notes.get_draft(rel)
    check("get_draft 读回草稿内容", got.get("draft") and got["draft"]["content"] == "草稿内容第二版", str(got))
    check("草稿文件保存在 data/notes/.meta/drafts 下",
          len(list((notes.notes_root() / ".meta" / "drafts").glob("*.json"))) >= 1)
    same = notes.save_draft(rel, "磁盘正文第一版")
    check("save_draft 内容与磁盘一致时自动清除草稿", same.get("cleared") is True and notes.get_draft(rel).get("draft") is None, str(same))
    notes.save_draft(rel, "待保存草稿")
    notes.save_note(rel, "正式保存正文")
    check("save_note 保存后草稿被清除", notes.get_draft(rel).get("draft") is None)
    notes.save_draft(rel, "再次草稿")
    disc = notes.discard_draft(rel)
    check("discard_draft 丢弃草稿", disc.get("removed") is True and notes.get_draft(rel).get("draft") is None, str(disc))
    check("discard_draft 对无草稿笔记幂等", notes.discard_draft(rel).get("removed") is False)

    # 重命名笔记时草稿随路径迁移
    notes.save_draft(rel, "重命名前草稿")
    renamed = notes.rename_note(rel, "长文笔记改名.md")
    new_rel = renamed["path"]
    check("重命名笔记后草稿迁移到新路径",
          notes.get_draft(new_rel).get("draft", {}).get("content") == "重命名前草稿"
          and notes.get_draft(rel).get("draft") is None, str(renamed))

    # 重命名目录时草稿随目录迁移
    notes.create_folder("", "草稿目录")
    folder_note = notes.create_note("草稿目录", "目录内笔记", ".md", "目录正文")
    notes.save_draft(folder_note["path"], "目录草稿")
    notes.rename_folder("草稿目录", "草稿目录改名")
    moved_rel = folder_note["path"].replace("草稿目录/", "草稿目录改名/", 1)
    check("重命名目录后目录内笔记草稿迁移",
          notes.get_draft(moved_rel).get("draft", {}).get("content") == "目录草稿", moved_rel)

    # 删除笔记时清理草稿
    del_note = notes.create_note("", "删除草稿笔记", ".md", "x")
    notes.save_draft(del_note["path"], "删除前草稿")
    notes.delete_note(del_note["path"])
    check("删除笔记后草稿文件被清理", notes.get_draft(del_note["path"]).get("draft") is None)

    bad = []
    for bad_path in ("../outside.md", "..\\outside.md", "C:/Windows/win.ini", ""):
        try:
            notes.get_draft(bad_path)
        except ValueError:
            bad.append(bad_path)
        except Exception:  # noqa: BLE001
            pass
    check("草稿路径校验拒绝路径穿越 / 绝对路径 / 空路径", len(bad) == 4, str(bad))
    try:
        notes.save_draft("不存在目录/不存在.md", "x")
        missing_raised = False
    except FileNotFoundError:
        missing_raised = True
    check("对不存在的笔记保存草稿抛出 FileNotFoundError", missing_raised)


def test_http_apis():
    print("== 3. HTTP：/api/search、/api/notes/draft、/api/remote/security、/api/remote/audit/anchor ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd.desktop_token = ""
    httpd.web_token = ""
    port = httpd.server_port
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        st, raw = _http_call(port, "GET", "/api/search?q=" + "%E7%BD%91%E7%BB%9C")
        r = json.loads(raw)
        check("GET /api/search?q= 返回聚合分组",
              st == 200 and r.get("ok") and any(g["kind"] == "note" for g in r.get("groups") or []), raw[:200])
        st, raw = _http_call(port, "GET", "/api/search?q=")
        r = json.loads(raw)
        check("GET /api/search 空查询返回 total=0", st == 200 and r.get("total") == 0, raw[:200])

        note = notes.create_note("", "接口草稿笔记-" + util.now_str().replace(" ", "-").replace(":", ""), ".md", "磁盘正文")
        rel = note["path"]
        st, raw = _http_call(port, "POST", "/api/notes/draft",
                             {"path": rel, "content": "接口草稿内容"})
        r = json.loads(raw)
        check("POST /api/notes/draft 保存草稿", st == 200 and r.get("ok") and r["draft"]["content"] == "接口草稿内容", raw[:200])
        st, raw = _http_call(port, "GET", "/api/notes/draft?path=" + urllib.parse.quote(rel))
        r = json.loads(raw)
        check("GET /api/notes/draft 读取草稿", st == 200 and r.get("draft") and r["draft"]["content"] == "接口草稿内容", raw[:200])
        st, raw = _http_call(port, "POST", "/api/notes/draft/discard", {"path": rel})
        r = json.loads(raw)
        check("POST /api/notes/draft/discard 丢弃草稿", st == 200 and r.get("ok") and r.get("removed") is True, raw[:200])
        st, raw = _http_call(port, "GET", "/api/notes/draft?path=../evil.md")
        check("GET /api/notes/draft 拒绝路径穿越（400）", st == 400, raw[:160])
        st, raw = _http_call(port, "POST", "/api/notes/draft", {"path": "无/无.md", "content": "x"})
        check("POST /api/notes/draft 不存在笔记返回 404", st == 404, raw[:160])

        st, raw = _http_call(port, "GET", "/api/remote/security")
        sec = json.loads(raw)
        check("GET /api/remote/security 返回协议与 AES-GCM 实现",
              st == 200 and sec.get("preferred_protocol") == "v4" and sec.get("encrypted_protocols") == ["v4", "v3"]
              and sec.get("aes_gcm_backend") in ("cng", "pure") and sec.get("allow_legacy_v2") is True, raw[:240])
        st, raw = _http_call(port, "POST", "/api/remote/security", {"allow_legacy_v2": False})
        sec2 = json.loads(raw)
        check("POST /api/remote/security 关闭允许回退 v2 并持久化到 config.remote",
              st == 200 and sec2.get("allow_legacy_v2") is False and sec2.get("require_v3") is True
              and remote.allow_legacy_v2() is False, raw[:200])
        cfg = state.get_config()
        check("config.json → remote.allow_legacy_v2 生效", (cfg.get("remote") or {}).get("allow_legacy_v2") is False, str(cfg.get("remote")))
        st, raw = _http_call(port, "POST", "/api/remote/security", {"allow_legacy_v2": True})
        sec3 = json.loads(raw)
        check("POST /api/remote/security 重新允许回退 v2", st == 200 and sec3.get("allow_legacy_v2") is True, raw[:200])

        audit.clear_events()
        audit.log_event("remote_call", device_id="d1", method="ping", ok=True)
        st, raw = _http_call(port, "POST", "/api/remote/audit/anchor", {"label": "test"})
        ar = json.loads(raw)
        anchor = ar.get("anchor") or {}
        check("POST /api/remote/audit/anchor 导出锚点（含 head/checked/key_fp/hmac）",
              st == 200 and ar.get("ok") and anchor.get("name", "").startswith("anchor-")
              and len(anchor.get("head") or "") == 64 and anchor.get("checked") == 1
              and anchor.get("key_fp") and anchor.get("hmac"), raw[:240])
        st, raw = _http_call(port, "GET", "/api/remote/audit?limit=5")
        al = json.loads(raw)
        integ = al.get("integrity") or {}
        check("GET /api/remote/audit 返回 HMAC 审计链校验结果",
              st == 200 and integ.get("ok") is True and integ.get("checked") == 1 and int(integ.get("hmac_checked") or 0) == 1,
              raw[:400])
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_ui_anchors():
    print("== 4. 三端 UI 静态锚点 ==")
    dialogs = (ROOT / "windows_native" / "Dialogs.cs").read_text(encoding="utf-8")
    operations = (ROOT / "windows_native" / "Operations.cs").read_text(encoding="utf-8")
    palette = (ROOT / "windows_native" / "PaletteDialog.cs").read_text(encoding="utf-8")
    notes_cs = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    themed = (ROOT / "windows_native" / "ThemedDialogs.cs").read_text(encoding="utf-8")
    program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8")
    reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    backup_views = (ROOT / "windows_native" / "BackupViews.cs").read_text(encoding="utf-8")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8")

    nat_missing = missing(dialogs, (
        'Btn("数据备份…", (s, e) => OpenDataBackups(dlg))',
        "private async void OpenDataBackups(IWin32Window owner = null)",
        'AccessibleName = "数据备份列表"',
        'Btn("立即备份", null, true)',
        'Btn("还原所选", null)',
        'backend.Post("api/data/restore", J.Make("name", name, "confirm", true, "safety_backup", true))',
        'backend.Post("api/data/backup", J.Make("label", "manual"))',
        'backend.Post("api/maintenance/policy",',
        "data_backup_enabled", "data_backup_interval_hours",
        'Btn("导出锚点", null)',
        'backend.Post("api/remote/audit/anchor", J.Make("label", "manual"))',
        'backend.Post("api/remote/security", J.Make("allow_legacy_v2", allowV2.Checked))',
        'backend.Get("api/remote/security")',
        "允许回退 v2",
        "DialogFooter(new Button[] { openDir, auditBtn, backupsBtn }, new Button[] { savePolicy, close })",
        "Observe(RefreshFixes(false)); Observe(RefreshDevices(false));",
    ))
    check("原生 Dialog.cs：维护弹窗数据备份入口 / 备份弹窗（列表 / 立即备份 / 校验还原确认 / 自动备份）/ 审计锚点 / 允许回退 v2 开关", not nat_missing, str(nat_missing))
    nat_backup_missing = missing(dialogs, (
        "var layout = Stack(24, 6, 34, 6, -100, 6, 56, 8, 34, 6, 22, 6, 40, 6, 40);",
        'AccessibleName = "搜索数据备份"', 'AccessibleName = "数据备份筛选"',
        'Btn("导入备份…", null)', 'Btn("导出所选…", null)', 'Btn("删除所选", null)',
        'backend.Post("api/data/restore/preview"', 'backend.Post("api/data/backups/export"',
        'backend.Post("api/data/backup/import"', 'backend.Post("api/data/backups/delete"',
        "BackupAutoText(", "BackupPreviewMessage(", "BackupLabelChip(",
        'filterKind.Items.AddRange(new object[] { "全部备份", "手动备份", "自动备份", "导入备份", "还原前备份", "校验失败" })',
    )) + missing(backup_views, (
        "internal sealed class DataBackupList", "internal sealed class DataBackupPanel",
        "DrawChip(", "EmptyTitle", "EmptyHint", "校验失败",
    )) + missing(reg, (
        "数据备份与还原弹窗（v3.0.58）", "数据备份与还原底部按钮被裁切",
        'RequireDialogButtonBottomGap(f, 24, "数据备份与还原弹窗")',
        "backupList.Height >= 160",
    ))
    check("原生数据备份与还原弹窗（v3.0.58 增强）：搜索 / 标签筛选 / 标签胶囊与空状态插画 / 差异预览还原 / 导出导入删除 / 自动备份状态与保留同行高 + 回归断言", not nat_backup_missing, str(nat_backup_missing))
    nat_ops_missing = missing(operations, (
        "DeviceTransportText", "加密 v4", "加密 v3", "未加密 v2", "DeviceTransportText(d)",
        "NotifyFixTransitions", "NotifyTray", "ShowBalloonTip(4000",
        "修改方案已执行完成", "修改方案执行失败", "一键还原已完成", "一键还原失败",
    ))
    check("原生 Operations.cs：设备卡片 / 顶栏显示传输加密标记 + 方案完成 / 失败与还原完成 / 失败托盘通知", not nat_ops_missing, str(nat_ops_missing))
    nat_pal_missing = missing(palette, (
        "private void TogglePalette()", "private void OpenPalette()", "api/search?q=",
        'AccessibleName = "全局搜索输入框"', 'AccessibleName = "全局搜索结果列表"', "PaletteRunItem",
        "SelectDevice(", "notesController.OpenNoteAsync", "fixList.SelectId", "toolsController.LaunchAsync",
    )) + missing(notes_cs, ("if (keyData == (Keys.Control | Keys.K)) { TogglePalette(); return true; }",))
    check("原生 PaletteDialog.cs + Ctrl+K：全局搜索面板（/api/search）并跳转笔记 / 设备 / 操作记录 / 常用工具", not nat_pal_missing, str(nat_pal_missing))
    nat_notes_missing = missing(notes_cs, (
        "draftTimer", "SaveDraftAsync", 'api/notes/draft', "api/notes/draft/discard", "恢复未保存草稿",
        "DiscardDraftAsync", "restoredDraft",
    ))
    check("原生 NotesDialog.cs：未保存草稿自动保存（1.5s）+ 打开笔记检测草稿并询问恢复 / 丢弃 + 保存清除草稿", not nat_notes_missing, str(nat_notes_missing))
    nat_scale_missing = missing(themed, (
        "internal static Rectangle FitDialogBounds(Rectangle workingArea, int width, int height, int minHeight)",
        "StartPosition = FormStartPosition.Manual", "dialog.Location = new Point(sx, sy);",
    )) + missing(reg, (
        "private async Task VisualScaleProbe(string directory, Action<string> log)",
        "FitDialogBounds(area, w, h, 240)", "f.Scale(new SizeF(scalePct / 100f, scalePct / 100f))",
        "maintenance-\" + scalePct + \".png", "await VisualScaleProbe(directory, log);",
        "PASS 视觉回归探针（v3.0.58）",
    )) + missing(program, ("Observe(RefreshFixes(false)); return;",))
    check("原生多显示器 / 125%-150% 缩放：FitDialogBounds + SurfaceDialog 工作区居中 + VisualScaleProbe 截图与越界 / 重叠断言", not nat_scale_missing, str(nat_scale_missing))
    toast_cs = (ROOT / "windows_native" / "Toast.cs").read_text(encoding="utf-8")
    design_tokens_cs = (ROOT / "windows_native" / "DesignTokens.cs").read_text(encoding="utf-8")
    tk_theme = (ROOT / "app" / "desktop" / "theme.py").read_text(encoding="utf-8")
    from app import design_tokens as _dt13
    nat_polish_missing = missing(design_tokens_cs, (
        "DensityComfortableControl = 38, DensityComfortableRow = 44",
        "DensityCompactControl = 32, DensityCompactRow = 36",
    )) + missing(backup_views, ("internal bool Compact", "ItemHeight = value ? 44 : 52")) + missing(toast_cs, (
        "internal static class AppToast", "internal static void Show(Control owner, string message, string kind, int ms)",
        "internal static void Success(Control owner, string message)", "internal static void Error(Control owner, string message)",
        "Motion.FadeIn(form)", "Theme.SuccessBg", "Theme.DangerBg",
    )) + missing(dialogs, (
        "AppToast.Success(dlg, \"数据备份已创建\")", "AppToast.Error(dlg, \"创建数据备份失败\")",
        "AppToast.Success(dlg, \"数据备份已还原\")", "AppToast.Success(dlg, \"数据备份已删除\")",
        "AppToast.Success(dlg, \"数据备份已导出\")", "AppToast.Success(dlg, \"数据备份已导入\")",
    )) + missing(tk_theme, ("UI_DENSITY = _dt.DENSITY", "def density_metrics(name: str = \"comfortable\") -> dict:",
                            "kind: str = \"info\"", "win._itexe_toast_kind = kind", "C.get(\"green_text\")", "C.get(\"red_text\")"))
    check("第 13 项视觉精细度：统一语义轻提示 AppToast（success / error / info 语义色 + 减弱动态效果）/ 状态胶囊与空状态插画 / 密度 token 与 Tk 提示语义边框",
          not nat_polish_missing
          and _dt13.density_metrics("compact").get("controlHeight") == 32
          and _dt13.density_metrics("comfortable").get("rowHeight") == 44
          and _dt13.normalize_density("compact") == "compact" and _dt13.normalize_density("bogus") == "comfortable",
          str(nat_polish_missing))
    nat_autofit_missing = missing(themed, (
        "internal static int RequiredDialogRowHeight(Control c, int width)",
        "internal static bool AutoFitDialog(Form dialog)",
        "dialog.Load += delegate { AutoFitDialog(dialog); };",
        "frame.Layout += delegate { layout(); };",
    )) + missing(reg, (
        "private static void RequireDialogLayoutHealth(Form f, string label)",
        "RequireDialogLayoutHealth(dialog, title);",
        "dialog.Opacity >= 0.999",
        "new int[] { 100, 125, 150, 175 }",
        "new int[] { 125, 150, 175 }",
        'theme-" + themeName + "-" + scalePct + ".png',
        "四主题（default / night / eye / ink）× 100% / 125% / 150%",
        "缩放后控件超出弹窗范围",
    ))
    check("原生第 1 项：弹窗布局自适应 AutoFitDialog / 行高测量 + 全部弹窗统一布局健康断言（控件不越界 / 按钮不重叠 / 底部留白）+ 四主题 × 100-175% 缩放视觉矩阵", not nat_autofit_missing, str(nat_autofit_missing))

    web_missing = missing(web_index, (
        'id="btnMaintBackups"', 'id="dataBackupModal"', 'id="btnDataBackupCreate"', 'id="btnDataBackupRestore"',
        'id="btnDataBackupAutoSave"', 'id="dataBackupAuto"', 'id="dataBackupInterval"', 'id="dataBackupList"',
        'id="btnDataBackupExport"', 'id="btnDataBackupImport"', 'id="btnDataBackupDelete"',
        'id="dataBackupSearch"', 'id="dataBackupFilter"', 'id="dataBackupAutoInfo"', 'id="dataBackupFile"',
        'data-density="comfortable"', 'data-density="compact"', 'class="density-item"',
        'id="btnAuditAnchor"', 'id="auditAllowV2"', 'id="auditSecurityInfo"',
        'id="commandPaletteModal"', 'id="paletteInput"', 'id="paletteResults"', 'id="btnClosePalette"',
    )) + missing(web_app, (
        "function openDataBackups()", "function createDataBackup()", "function restoreSelectedDataBackup()",
        "function saveDataBackupPolicy()", "function refreshAuditSecurity()", "function exportAuditAnchor()",
        "function toggleAuditAllowV2()", "function deviceTransportLabel(d)", "device-tag transport",
        "function openPalette()", "function paletteSearch()", "function paletteRun(item)", "/api/search?q=",
        "function visibleDataBackups()", "function backupAutoText(auto)", "function exportSelectedDataBackup()",
        "function importDataBackupsFromFile(file)", "function deleteSelectedDataBackup()",
        "/api/data/restore/preview", "/api/data/backups/delete", "/api/data/backup/upload",
        "差异预览：将更新 ", "dataBackupAutoInfo", "status-chip", "empty-glyph",
        "function densityApply(name, persist)", "function densityNormalize(name)", "itexe_density",
        "function toastOk(msg, ms)", "function toastErr(msg, ms)", "data-kind",
        "DENSITY_LABELS", "已切换界面密度：",
        "notesScheduleDraftSave", "/api/notes/draft", "/api/notes/draft/discard", "检测到这篇笔记有未保存的草稿",
        "(e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && String(e.key || '').toLowerCase() === 'k'",
        "if (!$('#dataBackupModal').classList.contains('hidden')) { closeDataBackups(); return; }",
        "if (paletteOpen()) { closePalette(); return; }",
    )) + missing(web_css, (
        ".device-tag.transport.secure", ".data-backup-item", ".command-palette-modal", ".palette-item.selected",
        ".op-card.palette-target", ".data-backup-toolbar", ".status-chip", ".status-chip.success",
        ".status-chip.danger", ".audit-empty .empty-glyph", ".data-backup-chips",
        'html[data-density="compact"]', ".density-item", ".theme-menu-divider",
        '.toast[data-kind="success"]', '.toast[data-kind="error"]',
    ))
    check("Web：数据备份弹窗（搜索筛选 / 差异预览还原 / 导出 / 上传导入 / 删除 / 自动备份状态 / 状态胶囊与空状态插画）/ 审计锚点与允许回退 v2 / 设备传输加密标记 / Notes 草稿恢复 / Ctrl+K 命令面板与样式", not web_missing, str(web_missing))

    tk_missing = missing(tk, (
        "def open_data_backups_dialog(self)", 'PillButton(clean_row2, "数据备份…", command=self.open_data_backups_dialog',
        "data_backup.create_backup(", "data_backup.restore_backup(", "data_backup.list_backups()",
        "data_backup.preview_restore(", "data_backup.export_backup(", "data_backup.import_backup(",
        "data_backup.delete_backup(", "def auto_status_text(", "state_data[\"auto\"]",
        "search_var = tk.StringVar", "filter_var = tk.StringVar",
        "差异预览：将更新 ", 'PillButton(foot, "导出所选…"', 'PillButton(foot, "导入备份…"', 'PillButton(foot, "删除所选"',
        "data_backup_enabled", "data_backup_interval_hours",
        'PillButton(foot, "导出锚点", command=export_anchor', "audit.create_anchor(",
        "允许回退 v2（无传输加密）", "remote.security_status()", "remote.clear_transport_cache()",
        "devices.transport_label(transport)", "transport_label(transport)",
        "def _on_ctrl_k(self, event=None)", "def open_palette(self):", "global_search.search_all(q, 8)",
        "def _tray_notify(self, title: str, message: str)", "self._tray_notify(\"修改方案已执行完成\"",
        "self._tray_notify(\"修改方案执行失败\"", "self._tray_notify(\"一键还原已完成\"", "self._tray_notify(\"一键还原失败\"",
        'root.bind_all("<Control-k>", self._on_ctrl_k, add="+")',
    )) + missing(tk_notes, (
        "def _draft_tick(self):", "def _schedule_draft_save(self):", "notes.save_draft(self.current_path",
        "notes.get_draft(self.current_path)", "notes.discard_draft(self.current_path)", "恢复未保存草稿",
    ))
    check("Tk：数据备份弹窗（搜索筛选 / 差异预览还原 / 导出导入删除 / 自动备份状态）/ 审计锚点与允许回退 v2 / 设备传输加密 / Notes 草稿 / Ctrl+K 面板 / 托盘通知", not tk_missing, str(tk_missing))


def test_visual_regression():
    print("== 5. 视觉回归工具 tools/visual_regression.py ==")
    work = Path(tempfile.mkdtemp(prefix="itexe_visual_"))
    try:
        base = work / "base"
        cand = work / "cand"
        diff = work / "diff"
        base.mkdir()
        cand.mkdir()

        def make(path, color=(240, 244, 241), stripe=None, size=(240, 160), noise=0):
            im = Image.new("RGB", size, color)
            d = ImageDraw.Draw(im)
            d.rectangle([20, 20, 120, 60], fill=(22, 121, 79))
            d.text((24, 90), "Windows AI Helper", fill=(30, 40, 35))
            if stripe:
                d.rectangle([0, stripe, size[0], stripe + 10], fill=(200, 60, 50))
            if noise:
                px = im.load()
                for y in range(0, size[1], 7):
                    for x in range(0, size[0], 11):
                        r, g, b = px[x, y]
                        px[x, y] = (min(255, r + noise), min(255, g + noise), min(255, b + noise))
            im.save(path, "PNG")

        make(base / "same.png")
        make(cand / "same.png")
        r = visual_regression.compare_images(cand / "same.png", base / "same.png")
        check("相同截图比对通过（diff_pixels=0）", r["ok"] and r["diff_pixels"] == 0 and r["diff_ratio"] == 0.0, str(r))

        make(base / "tiny.png")
        make(cand / "tiny.png", noise=4)
        r = visual_regression.compare_images(cand / "tiny.png", base / "tiny.png", tolerance=12, max_ratio=0.005)
        check("微小抗锯齿噪声（通道差 <= tolerance）视为通过", r["ok"], str(r))
        r = visual_regression.compare_images(cand / "tiny.png", base / "tiny.png", tolerance=1, max_ratio=0.005,
                                             diff_path=diff / "tiny.diff.png")
        check("收紧 tolerance 后同一噪声被判失败并输出差异图", (not r["ok"]) and r["diff_pixels"] > 0 and Path(r["diff_image"]).is_file(), str(r))

        make(base / "big.png")
        make(cand / "big.png", stripe=100)
        r = visual_regression.compare_images(cand / "big.png", base / "big.png", diff_path=diff / "big.diff.png")
        check("明显差异（色块位移）判失败并统计差异比例 / 最大通道差",
              (not r["ok"]) and r["diff_ratio"] > 0.005 and r["max_diff"] >= 100 and Path(r["diff_image"]).is_file(), str(r))

        make(base / "size.png", size=(240, 160))
        make(cand / "size.png", size=(300, 160))
        r = visual_regression.compare_images(cand / "size.png", base / "size.png")
        check("尺寸不一致直接判失败", (not r["ok"]) and "尺寸不一致" in r["reason"], str(r))
        r = visual_regression.compare_images(cand / "missing.png", base / "same.png")
        check("缺少候选截图判失败", (not r["ok"]) and r["reason"] == "缺少候选截图", str(r))

        report = visual_regression.compare_dirs(cand, base, report_dir=diff, only=["same.png", "big.png"])
        check("compare_dirs 逐张比对并汇总 failed / total",
              report["ok"] is False and report["total"] == 2 and report["failed"] == 1, str(report)[:260])
        only_ok = visual_regression.compare_dirs(cand, base, report_dir=diff, only=["same.png"])
        check("--only 限定只比对通过项时整体通过", only_ok["ok"] is True and only_ok["total"] == 1, str(only_ok)[:200])

        # CLI 退出码
        rc_ok = visual_regression.main(["compare", "--candidate", str(cand), "--baseline", str(base),
                                        "--report-dir", str(diff), "--only", "same.png"])
        rc_bad = visual_regression.main(["compare", "--candidate", str(cand), "--baseline", str(base),
                                         "--report-dir", str(diff), "--only", "big.png"])
        check("CLI compare 返回退出码 0（通过）/ 1（失败）", rc_ok == 0 and rc_bad == 1, f"{rc_ok}/{rc_bad}")

        upd_base = work / "base-update"
        rc_upd = visual_regression.main(["update", "--candidate", str(cand), "--baseline", str(upd_base), "--only", "big.png"])
        check("update 模式把候选截图写入基线目录（退出码 0）",
              rc_upd == 0 and (upd_base / "big.png").is_file() and (upd_base / "big.png").read_bytes() == (cand / "big.png").read_bytes())

        # 掩码：忽略动态区域（备份时间戳等）
        make(base / "mask.png")
        make(cand / "mask.png", stripe=100)
        r = visual_regression.compare_images(cand / "mask.png", base / "mask.png")
        check("未加掩码时动态区域差异判失败", r["ok"] is False, str(r)[:160])
        r = visual_regression.compare_images(cand / "mask.png", base / "mask.png", masks=["0,100,240,11"])
        check("masks 像素矩形忽略动态区域后判通过（记录 masked_pixels / diff_pixels=0）",
              r["ok"] is True and r["masked_pixels"] == 2640 and r["diff_pixels"] == 0, str(r)[:240])
        r = visual_regression.compare_images(cand / "mask.png", base / "mask.png", masks=["0,62%,100%,8%"])
        check("masks 支持百分比坐标（0,62%,100%,8% 覆盖动态条带）",
              r["ok"] is True and r["masked_pixels"] == 3120 and r["diff_pixels"] == 0, str(r)[:220])
        pm = visual_regression.parse_mask("25%, 25%, 50%, 50%", 240, 160)
        check("parse_mask 百分比解析正确并裁剪", pm == (60, 40, 120, 80), str(pm))
        rep_m = visual_regression.compare_dirs(cand, base, report_dir=diff, only=["mask.png"],
                                               masks={"mask.png": ["0,100,240,11"]})
        check("compare_dirs masks 按路径忽略动态区域通过", rep_m["ok"] is True and rep_m["total"] == 1, str(rep_m)[:220])
        rc_mask = visual_regression.main(["compare", "--candidate", str(cand), "--baseline", str(base),
                                          "--report-dir", str(diff), "--only", "mask.png",
                                          "--mask", "mask.png=0,100,240,11"])
        check("CLI --mask REL=x,y,w,h 生效（退出码 0）", rc_mask == 0, str(rc_mask))

        # 仓库基线目录：真实原生回归截图（dialogs 模式输出，全量 66 张）
        baselines = ROOT / "tests" / "visual_baselines"
        needed = ("maintenance.png", "audit.png", "settings.png", "data-backups.png", "notes.png", "report.png",
                  "visual-scale/maintenance-125.png", "visual-scale/maintenance-150.png",
                  "visual-scale/maintenance-175.png")
        for theme_name in ("night", "eye", "ink"):
            for pct in (100, 125, 150):
                needed += (f"visual-scale/theme-{theme_name}-{pct}.png",)
        absent = [n for n in needed if not (baselines / n).is_file()]
        sizes = {}
        for n in needed:
            p = baselines / n
            if p.is_file():
                with Image.open(p) as im:
                    sizes[n] = im.size
        baseline_count = len(list(baselines.rglob("*.png"))) if baselines.is_dir() else 0
        check("tests/visual_baselines 收录全量弹窗截图（>= 66 张）含四主题 × 100/125/150% 与 175% 缩放基线",
              not absent and baseline_count >= 66 and all(w >= 200 and h >= 80 for w, h in sizes.values()),
              f"absent={absent} count={baseline_count} sizes={sizes}")
        if not absent:
            self_report = visual_regression.compare_dirs(baselines, baselines, report_dir=diff)
            check("基线目录全量自比对全部通过",
                  self_report["ok"] is True and self_report["total"] == baseline_count, str(self_report)[:200])
            m125 = sizes["visual-scale/maintenance-125.png"]
            m150 = sizes["visual-scale/maintenance-150.png"]
            m175 = sizes["visual-scale/maintenance-175.png"]
            base_m = sizes["maintenance.png"]
            check("125% / 150% / 175% 缩放截图尺寸随缩放递增（175% > 150% > 125% > 100%）",
                  m175[0] > m150[0] > m125[0] > base_m[0] and m175[1] > m150[1] > m125[1] > base_m[1],
                  f"{base_m} -> {m125} -> {m150} -> {m175}")
            check("四主题矩阵截图尺寸一致（night / eye / ink × 100% 与 maintenance.png 同尺寸）",
                  sizes["visual-scale/theme-night-100.png"] == base_m
                  and sizes["visual-scale/theme-eye-100.png"] == base_m
                  and sizes["visual-scale/theme-ink-100.png"] == base_m, str({k: sizes[k] for k in sizes if "theme-" in k}))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_hygiene():
    print("== 6. 版本 / C# 5 语法 / 禁用词 / 编码 ==")
    ver = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    check("版本号保持 native 3.0.58 / app 1.48（不升版本）",
          str(ver.get("native")) == "3.0.58" and str(ver.get("app")) == "1.48", str(ver))
    cs_files = ["PaletteDialog.cs", "Dialogs.cs", "Operations.cs", "NotesDialog.cs", "ThemedDialogs.cs",
                "Program.cs", "RegressionDialogs.cs", "BackupViews.cs", "Toast.cs", "DesignTokens.cs"]
    bad_tokens = {}
    for name in cs_files:
        src = (ROOT / "windows_native" / name).read_text(encoding="utf-8")
        hits = [t for t in ("?.", "nameof(", "out var", "out _") if t in src]
        if any(('$"' in ln and '@"' not in ln) for ln in src.splitlines()):
            hits.append('$"')
        if hits:
            bad_tokens[name] = hits
    check("新增 / 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    changed = [
        "app/search.py", "app/notes.py", "app/devices.py", "app/desktop/controller.py", "app/desktop/notes_window.py",
        "app/data_backup.py", "app/maintenance.py", "app/design_tokens.py", "app/design_tokens.json",
        "app/desktop/theme.py",
        "server.py", "web/index.html", "web/app.js", "web/styles.css",
        "windows_native/PaletteDialog.cs", "windows_native/Dialogs.cs", "windows_native/Operations.cs",
        "windows_native/NotesDialog.cs", "windows_native/ThemedDialogs.cs", "windows_native/Program.cs",
        "windows_native/RegressionDialogs.cs", "windows_native/BackupViews.cs",
        "windows_native/Toast.cs", "windows_native/DesignTokens.cs",
        "tools/visual_regression.py", "tests/v3058_optimize_test.py", "tests/data_reliability_test.py",
    ]
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("改动源码 / 工具 / 测试无禁用词与缺字风险字符", not bad, str(bad))
    enc_bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    check("改动源码 / 工具 / 测试均为 UTF-8 无 BOM + LF", not enc_bad, str(enc_bad))


def main():
    test_search()
    test_note_drafts()
    test_http_apis()
    test_ui_anchors()
    test_visual_regression()
    test_hygiene()
    try:
        shutil.rmtree(DATA_DIR, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass
    print(f"\nv3.0.58 优化项测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
