"""v3.0.56 回归测试：高危修改方案批准按钮可点击，二次确认后强制批准（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.56 / app 1.46，保留 v3.0.55 / v1.45 等历史文档）；
- 后端 app/fixes.py / server.py：未 force 返回 requires_confirm + risk 且不执行；
  force=true 后执行并记录 lint_override / lint_override_at；
- 三端静态锚点：按钮不再因 lint_violations 禁用、高风险提醒文案、二次确认与 force 提交；
- Tk approve_fix 行为探针（伪确认 + 拦截 fixes.approve_fix 参数）；
- Web 真实页面 Playwright 探针（隔离数据目录启动 server.py）；
- C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3056_test.py
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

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


def make_http(base):
    def req(method, path, body=None, timeout=30):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(text)
            except Exception:  # noqa: BLE001
                return exc.code, text
    return req


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(predicate, timeout=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if predicate():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)
    return False


def main():
    print("== 1. 版本号与文档记录 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.56.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.56 / app 1.46，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.56 / v1.46 高危修改方案二次确认批准并保留 v3.0.55 / v1.45 历史记录",
          all(k in build_native for k in ("高危修改方案二次确认批准（v3.0.56",
                                          "原生 v3.0.56", "桌面版 v1.46", "v3056_test.py",
                                          "SSH 终端多主机会话保持、去底部提示、AI 输出样式与当前会话导出文件名优化（v3.0.55",
                                          "原生 v3.0.55", "桌面版 v1.45"))
          and all(k in readme for k in ("v3.0.56", "Setup-3.0.56.exe", "v1.46", "高危修改方案二次确认批准",
                                        "### v3.0.56 原生管理端安装版", "最新版为 v3.0.56",
                                        "### v3.0.55 原生管理端安装版（历史版本", "Setup-3.0.55.exe", "v1.45",
                                        "继续批准需二次确认", "lint_override"))
          and all(k in usage_txt for k in ("Windows AI助手（v1.48 桌面版）使用说明", "v1.46 更新", "v3.0.56",
                                           "高危修改方案二次确认批准", "v1.45 更新", "v3.0.55"))
          and "Handoff 文档：Windows AI助手 v3.0.56 / v1.46" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    data_dir = Path(tempfile.mkdtemp(prefix="itexe_v3056_"))
    os.environ["ITEXE_DATA_DIR"] = str(data_dir)
    os.environ["ITEXE_NO_ELEVATE"] = "1"
    from app import fixes, state  # noqa: E402
    import server  # noqa: E402

    print("== 2. 后端：高危方案未确认不执行，force=true 才批准并记录 lint_override ==")
    risk_cmd = "Write-Output 'force-ok' # reg delete demo"
    fix = fixes.create_fix_from_proposal({
        "title": "清理残留注册表项",
        "problem": "测试残留安装记录",
        "solution": "备份后删除残留注册表项",
        "commands": risk_cmd,
        "rollback_instructions": "无需还原",
        "rollback_commands": "",
    })
    check("create_fix_from_proposal 命中 reg delete 规则并写入 lint_violations",
          fix.get("status") == "pending" and fix.get("lint_violations") == ["禁止使用 reg delete 删除注册表项"],
          str(fix.get("lint_violations")))
    ok0, payload0 = fixes.approve_fix(fix["id"])
    check("fixes.approve_fix 未带 force 返回 requires_confirm 载荷且方案保持 pending",
          ok0 is False and isinstance(payload0, dict) and payload0.get("requires_confirm") is True
          and payload0.get("risk") == ["禁止使用 reg delete 删除注册表项"]
          and "高风险操作需要二次确认" in payload0.get("error", "")
          and state.get_fix(fix["id"]).get("status") == "pending",
          str(payload0))

    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    req = make_http(f"http://127.0.0.1:{httpd.server_port}")
    try:
        st0, r0 = req("POST", f"/api/fixes/{fix['id']}/approve", {})
        check("POST /api/fixes/<id>/approve 未带 force 返回 400 + requires_confirm + risk，且不启动执行",
              st0 == 400 and r0.get("ok") is False and r0.get("requires_confirm") is True
              and r0.get("risk") == ["禁止使用 reg delete 删除注册表项"]
              and state.get_fix(fix["id"]).get("status") == "pending",
              f"st={st0} r={str(r0)[:240]}")
        st1, r1 = req("POST", f"/api/fixes/{fix['id']}/approve", {"force": True}, timeout=60)
        check("POST /api/fixes/<id>/approve 带 force=true 批准执行（200）",
              st1 == 200 and r1.get("ok") is True and (r1.get("fix") or {}).get("id") == fix["id"],
              f"st={st1} r={str(r1)[:240]}")
        end = time.monotonic() + 40
        cur = {}
        while time.monotonic() < end:
            cur = state.get_fix(fix["id"]) or {}
            if cur.get("status") in ("done", "failed"):
                break
            time.sleep(0.1)
        check("force 批准后执行成功：status=done / exit_code=0 / 输出 force-ok / 记录 lint_override",
              cur.get("status") == "done" and cur.get("exit_code") == 0
              and "force-ok" in (cur.get("stdout") or "")
              and cur.get("lint_override") is True and bool(cur.get("lint_override_at")),
              str({k: cur.get(k) for k in ("status", "exit_code", "stdout", "stderr", "lint_override")}))
    finally:
        httpd.shutdown()
        httpd.server_close()

    print("== 3. 三端静态锚点：按钮不禁用 + 高风险提醒 + 二次确认后 force 提交 ==")
    web_src = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    tk_src = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    nat_src = (ROOT / "windows_native" / "Operations.cs").read_text(encoding="utf-8")
    check("Web app.js：获批按钮不再因 lint 禁用，高风险提醒 + confirm 列出规则 + force=true 提交",
          "(lint ? ' disabled' : '')" not in web_src
          and not missing(web_src, (
              "高风险操作提醒（继续批准需二次确认）",
              "检测到高风险操作，继续批准需要二次确认：",
              "approve', { method: 'POST', body: { force: risks.length > 0 } }",
              "body: { force: true }",
              "err.requires_confirm",
          )),
          str(missing(web_src, ("高风险操作提醒（继续批准需二次确认）", "body: { force: risks.length > 0 }"))))
    check("Tk controller.py：PillButton 不再 disabled=bool(lint)，高风险确认后 force=bool(lint) 批准",
          "disabled=bool(lint)" not in tk_src
          and not missing(tk_src, (
              "高风险操作提醒（继续批准需二次确认）",
              "检测到高风险操作，继续批准需要二次确认：",
              '"批准高风险修改"',
              '"批准远程修改"',
              "fixes.approve_fix(fix_id, force=bool(lint))",
              "payload.get(\"error\") if isinstance(payload, dict) else payload",
          )),
          str(missing(tk_src, ("批准高风险修改", "fixes.approve_fix(fix_id, force=bool(lint))"))))
    check("原生 Operations.cs：approveButton 不再因 lint 置灰，高风险确认后 force=true 提交",
          "&&(lint==null||lint.Count==0)" not in nat_src
          and not missing(nat_src, (
              "private static List<string> LintMessages(Dictionary<string,object> f)",
              "approveButton.Enabled=f!=null&&statusText==\"pending\"",
              "高风险操作提醒（继续批准需二次确认）",
              "高风险操作确认",
              "仍要批准",
              "forceApprove=true",
              "J.Make(\"force\",action==\"approve\"&&forceApprove)",
          )),
          str(missing(nat_src, ("approveButton.Enabled=f!=null&&statusText==\"pending\"", "forceApprove=true"))))

    print("== 4. Tk approve_fix 行为探针（伪确认 + 拦截 fixes.approve_fix 参数） ==")
    from app.desktop import controller as controller_mod  # noqa: E402

    class FakeApp:
        pass

    def run_tk_approve(fix_item, answer):
        fake = FakeApp()
        fake.fixes = [dict(fix_item)]
        fake.root = object()
        confirms = []
        calls = []
        toasts = []
        refreshes = []

        def fake_confirm(title, msg):
            confirms.append((title, msg))
            return answer

        fake._confirm = fake_confirm
        fake.refresh_fixes = lambda force=False: refreshes.append(force)
        orig_approve = controller_mod.fixes.approve_fix
        orig_toast = controller_mod.show_toast
        controller_mod.fixes.approve_fix = lambda fid, force=False: (calls.append((fid, force)) or (True, {"id": fid, "status": "running"}))
        controller_mod.show_toast = lambda root, msg, ms=2800: toasts.append(msg)
        try:
            controller_mod.ControllerApp.approve_fix(fake, fix_item["id"])
        finally:
            controller_mod.fixes.approve_fix = orig_approve
            controller_mod.show_toast = orig_toast
        return confirms, calls, toasts, refreshes

    risk_remote = {
        "id": "fix-risk-tk", "title": "清理残留注册表项", "device_id": "dev-remote-1", "device_name": "WIN-lihuiyu",
        "device": "远程测试机", "lint_violations": ["禁止使用 reg delete 删除注册表项"],
    }
    confirms, calls, toasts, refreshes = run_tk_approve(risk_remote, True)
    check("Tk 高危远程方案：弹出「批准高风险修改」并列出规则与目标设备，确认后 force=True 批准并刷新",
          len(confirms) == 1 and confirms[0][0] == "批准高风险修改"
          and "禁止使用 reg delete 删除注册表项" in confirms[0][1]
          and "WIN-lihuiyu" in confirms[0][1] and "二次确认" in confirms[0][1]
          and calls == [("fix-risk-tk", True)] and refreshes == [True]
          and bool(toasts) and "已批准" in toasts[0],
          f"confirms={confirms} calls={calls} toasts={toasts} refresh={refreshes}")
    confirms, calls, toasts, refreshes = run_tk_approve(risk_remote, False)
    check("Tk 高风险确认取消：不调用 approve_fix、不刷新、不提示已批准",
          len(confirms) == 1 and confirms[0][0] == "批准高风险修改"
          and calls == [] and refreshes == [] and toasts == [],
          f"confirms={confirms} calls={calls} toasts={toasts}")
    confirms, calls, toasts, refreshes = run_tk_approve(
        {"id": "fix-normal-tk", "title": "普通远程方案", "device_id": "dev-remote-1", "device_name": "远程测试机",
         "lint_violations": []}, True)
    check("Tk 普通远程方案保留原「批准远程修改」确认，force=False 批准",
          len(confirms) == 1 and confirms[0][0] == "批准远程修改"
          and calls == [("fix-normal-tk", False)] and refreshes == [True],
          f"confirms={confirms} calls={calls}")

    print("== 5. Web 真实页面行为探针（Playwright + 隔离数据目录启动 server.py） ==")
    from playwright.sync_api import sync_playwright, expect  # noqa: E402
    web_root = Path(tempfile.mkdtemp(prefix="itexe_v3056_web_"))
    web_data = web_root / "data"
    web_data.mkdir()
    web_token = "v3056webtesttoken0123456789abcdef"
    web_fix = {
        "id": "fix-risk-web-demo", "title": "高风险清理测试（Web）", "problem": "测试残留注册表项",
        "solution": "备份后删除残留注册表项", "commands": "Write-Output 'web-force-ok' # reg delete demo",
        "rollback_instructions": "无需还原", "rollback_commands": "",
        "lint_violations": ["禁止使用 reg delete 删除注册表项"],
        "device_id": "local", "device_name": "本机", "session_id": "",
        "status": "pending", "created_at": "2026-12-31 13:48:48", "approved_at": None, "finished_at": None,
        "backup_path": "", "exit_code": None, "stdout": "", "stderr": "", "elevated": False,
        "rollback_status": None, "rollback_exit_code": None, "rollback_stdout": "", "rollback_stderr": "",
        "rollback_finished_at": None,
    }
    (web_data / "fixes.json").write_text(json.dumps([web_fix], ensure_ascii=False), encoding="utf-8")
    (web_data / "ui_state.json").write_text('{"active_device":"local"}', encoding="utf-8")
    web_port = free_port()
    env = os.environ.copy()
    env.update(ITEXE_DATA_DIR=str(web_data), ITEXE_WEB_TOKEN=web_token, ITEXE_NO_ELEVATE="1")
    web_log = web_root / "server.log"
    logf = open(web_log, "wb")
    proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "server.py"), "--port", str(web_port), "--no-browser"],
                            cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{web_port}"
    try:
        assert wait_for(lambda: urllib.request.urlopen(base + "/api/status", timeout=1).status == 200, 25), \
            web_log.read_text(encoding="utf-8", errors="replace")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            dialogs = []
            page_errors = []

            def on_dialog(dialog):
                dialogs.append(dialog.message)
                dialog.accept()

            page.on("dialog", on_dialog)
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.goto(base + "/?token=" + web_token)
            approve_btn = page.locator('.approve-btn[data-action="approve"]')
            expect(approve_btn).to_be_visible(timeout=15000)
            lint_text = page.locator(".lint-box").inner_text()
            check("Web 页面：命中 lint 的高危方案显示提醒，且「批准并执行」按钮可点击（未禁用）",
                  approve_btn.is_enabled()
                  and "高风险操作提醒（继续批准需二次确认）" in lint_text
                  and "禁止使用 reg delete 删除注册表项" in lint_text and not page_errors,
                  f"enabled={approve_btn.is_enabled()} lint={lint_text[:160]} err={page_errors[:2]}")
            approve_btn.click()
            check("Web 页面：点击批准弹出高风险二次确认，文案列出命中规则",
                  wait_for(lambda: len(dialogs) >= 1, 10)
                  and "检测到高风险操作，继续批准需要二次确认" in dialogs[0]
                  and "禁止使用 reg delete 删除注册表项" in dialogs[0],
                  str(dialogs)[:260])

            def fetch_fixes():
                request = urllib.request.Request(base + "/api/fixes", headers={"X-ITEXE-Token": web_token})
                with urllib.request.urlopen(request, timeout=3) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            done = wait_for(lambda: any(f.get("id") == "fix-risk-web-demo" and f.get("status") == "done"
                                        for f in fetch_fixes().get("fixes", [])), 45)
            cur = next((f for f in fetch_fixes().get("fixes", []) if f.get("id") == "fix-risk-web-demo"), {})
            check("Web 页面：确认后带 force=true 批准执行，状态 done / exit_code=0 / lint_override / 输出正确",
                  done and cur.get("status") == "done" and cur.get("exit_code") == 0
                  and cur.get("lint_override") is True and "web-force-ok" in (cur.get("stdout") or ""),
                  str({k: cur.get(k) for k in ("status", "exit_code", "stdout", "stderr", "lint_override")}))
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
        logf.close()
        shutil.rmtree(web_root, ignore_errors=True)

    print("== 6. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {
        "Operations.cs": nat_src,
        "RegressionDialogs.cs": (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8"),
    }
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {}
    for name, src in changed_cs.items():
        hits = [t for t in cs_tokens if t in src]
        if hits:
            bad_tokens[name] = hits
    check("v3.0.56 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）",
          not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "app/fixes.py", "server.py", "web/app.js", "app/desktop/controller.py",
        "windows_native/Operations.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3056_test.py",
        "tests/v3042_test.py", "tests/v3043_test.py", "tests/v3044_test.py", "tests/v3045_test.py",
        "tests/v3046_test.py", "tests/v3047_test.py", "tests/v3048_test.py", "tests/v3049_test.py",
        "tests/v3050_test.py", "tests/v3051_test.py", "tests/v3052_test.py", "tests/v3053_test.py",
        "tests/v3054_test.py", "tests/v3055_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.56.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.56 改动文件无禁用词与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）",
          not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.56.md")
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
    check("v3.0.56 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.56 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
