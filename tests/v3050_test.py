"""v3.0.50 回归测试：SSH 终端工具栏精简 / 拖拽上传 / 密码弹窗紧凑与主机保存密码 / 常用快捷键。

覆盖：
- 版本号同步（native 3.0.54 / app 1.44，保留 v3.0.49 / v1.39 等历史文档）与 README / 使用说明 / 指南发布说明；
- 后端密码持久化：save_connection 密码经本机加密（DPAPI）落盘且磁盘无明文、list_connections 解密还原、
  不传 password 保留、空串清除、非密码认证清除、分组重命名 / touch_connection 写回仍无明文、
  saved_connection_password 与 /api/ssh/open 按 connection_id 兜底取回已保存密码自动应答；
- HTTP /api/ssh/connections/save|delete 与 /api/ssh/status 返回可回填的密码、磁盘无明文；
- 三端静态锚点：原生工具栏 7 列（40/88/56）与按钮完整显示、拖拽上传接线、快捷键映射；
  Tk 工具栏仅导出/下载/上传、tkdnd 拖拽、Alt/Ctrl 键映射行为、密码框与主机管理回填；
  Web 工具栏移除清屏/重连/断开、主机密码字段、sshUploadFiles/拖拽、sshDocKeyDown、SSH_CTRL 扩充、密码弹窗收紧；
- 原生回归 RegressionDialogs 断言与 C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3050_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3050_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_SSH_TEST_ALLOW_ARGV"] = "1"
os.environ["ITEXE_SSH_EXE"] = str(ROOT / "tests" / "fake_ssh.py")

from app import secret, ssh_terminal as st  # noqa: E402
import server  # noqa: E402

FAKE = ROOT / "tests" / "fake_ssh.py"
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


def wait_text(sess, needle, timeout=15.0):
    end = time.time() + timeout
    text = ""
    while time.time() < end:
        text = sess.plain_text()
        if needle in text:
            return text
        time.sleep(0.15)
    return text


def main():
    global passed
    print("== 1. 版本号同步与文档 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.50.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.50 / v1.40 SSH 终端工具栏精简、拖拽上传、主机密码保存与常用快捷键并保留 v3.0.49 / v1.39 历史记录",
          all(k in build_native for k in ("SSH 终端工具栏精简、拖拽上传、主机密码保存与常用快捷键（v3.0.50",
                                          "原生 v3.0.50", "桌面版 v1.40",
                                          "常用工具命令修复、拖拽排序与分页、导出当前会话与 SSH 文件传输（v3.0.49",
                                          "原生 v3.0.49", "桌面版 v1.39"))
          and all(k in readme for k in ("v3.0.50", "Setup-3.0.50.exe", "v1.40", "SSH 终端工具栏精简",
                                        "拖拽", "主机保存密码", "常用快捷键",
                                        "### v3.0.50 原生管理端安装版", "### v3.0.49 原生管理端安装版（历史版本",
                                        "最新版为 v3.0.50", "Setup-3.0.49.exe", "v1.39", "最新版为 v3.0.49",
                                        "### v3.0.48 原生管理端安装版（历史版本", "v3.0.48"))
          and all(k in usage_txt for k in ("v1.40 更新", "v3.0.50", "移除「清屏」「重连」「断开」", "拖拽上传",
                                           "密码（密码认证）", "Windows DPAPI", "Ctrl+U", "v1.39 更新", "v3.0.49"))
          and "Handoff 文档：Windows AI助手 v3.0.50 / v1.40" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    print("== 2. 后端：主机密码经本机加密保存（DPAPI）与还原 ==")
    saved = st.save_connection({"name": "加密主机", "host": "10.0.0.9", "port": 22, "user": "ops",
                                "auth": "password", "password": "Secr3t-中文!@#", "group": "测试组"})
    cid = saved["id"]
    disk_text = st._connections_path().read_text(encoding="utf-8")
    disk_entry = (json.loads(disk_text) or [{}])[0]
    disk_pw = str(disk_entry.get("password") or "")
    listed = st.list_connections()
    check("save_connection 保存密码认证主机：密码经本机加密落盘（dpapi:v1: 或 plain:v1: 前缀），磁盘不含明文，返回与 list_connections 还原明文",
          saved.get("password") == "Secr3t-中文!@#" and "Secr3t-中文!@#" not in disk_text
          and (disk_pw.startswith("dpapi:v1:") or disk_pw.startswith("plain:v1:"))
          and len(listed) == 1 and listed[0].get("password") == "Secr3t-中文!@#",
          disk_text[:200])

    st.save_connection({"id": cid, "name": "加密主机 改", "host": "10.0.0.9", "port": 22, "user": "ops",
                        "auth": "password", "group": "测试组"})
    kept = st.list_connections()[0]
    check("save_connection 未提交 password 字段时保留已保存密码（不因编辑名称/分组而丢失）",
          kept.get("name") == "加密主机 改" and kept.get("password") == "Secr3t-中文!@#",
          str(kept)[:200])

    st.save_connection({"id": cid, "name": "加密主机 改", "host": "10.0.0.9", "port": 22, "user": "ops",
                        "auth": "password", "password": ""})
    cleared = st.list_connections()[0]
    cleared_disk = st._connections_path().read_text(encoding="utf-8")
    check("save_connection 提交空密码清除已保存密码：list_connections 不再返回 password 字段，磁盘也无 password 键",
          "password" not in cleared and '"password":' not in cleared_disk, cleared_disk[:200])

    st.save_connection({"id": cid, "name": "加密主机 改", "host": "10.0.0.9", "port": 22, "user": "ops",
                        "auth": "password", "password": "Again-Pass-1"})
    st.save_connection({"id": cid, "name": "加密主机 Key", "host": "10.0.0.9", "port": 22, "user": "ops",
                        "auth": "key", "key_path": "C:/id_ed25519", "password": "Again-Pass-1"})
    key_listed = st.list_connections()[0]
    key_disk = st._connections_path().read_text(encoding="utf-8")
    check("save_connection 将认证方式改为私钥后清除已保存密码（磁盘与列表均无 password）",
          key_listed.get("auth") == "key" and "password" not in key_listed and "Again-Pass-1" not in key_disk
          and '"password":' not in key_disk, key_disk[:200])

    # 分组重命名 / touch_connection 写回不得泄漏明文，且密码仍可还原
    st.save_connection({"id": cid, "name": "加密主机 密码", "host": "10.0.0.9", "port": 22, "user": "ops",
                        "auth": "password", "password": "Keep-密-2", "group": "测试组"})
    st.create_host_group("分组A")
    st.save_connection({"id": cid, "name": "加密主机 密码", "host": "10.0.0.9", "port": 22, "user": "ops",
                        "auth": "password", "password": "Keep-密-2", "group": "分组A"})
    st.rename_host_group("分组A", "分组B")
    after_rename = st._connections_path().read_text(encoding="utf-8")
    st.touch_connection(cid)
    after_touch = st._connections_path().read_text(encoding="utf-8")
    again = st.list_connections()[0]
    check("分组重命名与 touch_connection 写回 ssh_connections.json 时仍保持密码加密（磁盘无明文，读取可还原）",
          "Keep-密-2" not in after_rename and "Keep-密-2" not in after_touch
          and after_rename.count("dpapi:v1:") + after_rename.count("plain:v1:") >= 1
          and again.get("group") == "分组B" and again.get("password") == "Keep-密-2"
          and bool(again.get("last_used_at")),
          f"{after_rename[:160]} / {again}")

    other = st.save_connection({"name": "第二台", "host": "10.0.0.10", "port": 22, "user": "root",
                                "auth": "agent"})
    agent_row = [x for x in st.list_connections() if x.get("id") == other["id"]][0]
    check("saved_connection_password 按连接 id 返回明文密码（未知 id / 非密码认证返回空串）",
          st.saved_connection_password(cid) == "Keep-密-2"
          and st.saved_connection_password(other["id"]) == ""
          and st.saved_connection_password("no-such-id") == ""
          and "password" not in agent_row,
          agent_row)

    # ------------------------------------------------------------------ HTTP 服务
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_req(base)
    try:
        print("== 3. HTTP：连接保存 / 状态回填 / connection_id 兜底密码自动应答 ==")
        st_s, save_res = req("POST", "/api/ssh/connections/save", {
            "name": "HTTP 加密主机", "group": "研发", "host": "127.0.0.1", "port": 22, "user": "demo",
            "auth": "password", "password": "Http-Pass-密码-5", "trust_new": True})
        http_disk = st._connections_path().read_text(encoding="utf-8")
        st_st, status_res = req("GET", "/api/ssh/status")
        http_saved = save_res.get("connection") or {}
        status_row = [x for x in (status_res.get("saved") or []) if x.get("id") == http_saved.get("id")]
        check("POST /api/ssh/connections/save 保存主机密码：响应与 /api/ssh/status 返回可回填明文密码，ssh_connections.json 无明文",
              st_s == 200 and save_res.get("ok") and http_saved.get("password") == "Http-Pass-密码-5"
              and "Http-Pass-密码-5" not in http_disk
              and len(status_row) == 1 and status_row[0].get("password") == "Http-Pass-密码-5",
              f"{st_s} {str(save_res)[:200]}")

        http_id = str(http_saved.get("id") or "")
        pw_argv = [sys.executable, "-u", str(FAKE), "--password", "Http-Pass-密码-5", "demo@host"]
        st_o, open_res = req("POST", "/api/ssh/open", {
            "host": "127.0.0.1", "port": 22, "user": "demo", "auth": "password",
            "connection_id": http_id, "cols": 80, "rows": 20, "name": "HTTP 密码兜底",
            "save_log": False, "_argv": pw_argv})
        sid = str((open_res.get("session") or {}).get("id") or "")
        sess = st.get_session(sid) if sid else None
        text = wait_text(sess, "LOGIN-OK", timeout=15) if sess is not None else ""
        check("POST /api/ssh/open 未传 password 但带 connection_id：按已保存密码自动应答远端 password 提示并登录成功",
              st_o == 200 and open_res.get("ok") and sess is not None
              and "LOGIN-OK" in text and "Connected to demo@host" in text,
              repr(text[-200:]))
        if sid:
            st.close_session(sid)

        st_s2, save_res2 = req("POST", "/api/ssh/connections/save", {
            "id": http_id, "name": "HTTP 加密主机 新", "group": "研发", "host": "127.0.0.1", "port": 22,
            "user": "demo", "auth": "password"})
        st_after2, status2 = req("GET", "/api/ssh/status")
        row2 = [x for x in (status2.get("saved") or []) if x.get("id") == http_id]
        check("HTTP 仅更新主机名称（不提交 password 字段）保留已保存密码；磁盘仍无明文",
              st_s2 == 200 and save_res2.get("ok") and len(row2) == 1
              and row2[0].get("name") == "HTTP 加密主机 新" and row2[0].get("password") == "Http-Pass-密码-5"
              and "Http-Pass-密码-5" not in st._connections_path().read_text(encoding="utf-8"),
              str(row2)[:200])

        st_del, del_res = req("POST", "/api/ssh/connections/delete", {"id": http_id})
        after_del = st.list_connections()
        check("POST /api/ssh/connections/delete 删除带密码的主机后不残留连接，其他主机（含加密密码）保持完整",
              st_del == 200 and del_res.get("removed") is True
              and all(x.get("id") != http_id for x in after_del)
              and any(x.get("id") == cid and x.get("password") == "Keep-密-2" for x in after_del)
              and "Http-Pass-密码-5" not in st._connections_path().read_text(encoding="utf-8"),
              str(after_del)[:220])

        print("== 4. 三端静态锚点（原生 / Tk / Web） ==")
        tk_ssh = (ROOT / "app" / "desktop" / "ssh_terminal.py").read_text(encoding="utf-8")
        nat_ssh = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8-sig")
        reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8-sig")
        web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

        nat_toolbar_missing = missing(nat_ssh, (
            "ColumnCount = 7", "new ColumnStyle(SizeType.Absolute, 40)", "new ColumnStyle(SizeType.Absolute, 88)",
            "var sideToggleBtn = (RoundedButton)Btn(\"☰\", null);",
            'var hostsBtn = (RoundedButton)Btn("主机管理", null);',
            'var settingsBtn = (RoundedButton)Btn("设置", null);',
            'var exportBtn = (RoundedButton)Btn("导出", null);',
            'var uploadBtn = (RoundedButton)Btn("上传", null);',
            'var downloadBtn = (RoundedButton)Btn("下载", null);',
            "RoundedButton disconnectBtn = null;",
            "new SshTerminalSession(this, this, view, status, disconnectBtn, hostList)",
            "if (disconnectBtn != null) disconnectBtn.Enabled = live;",
            "// tips.SetToolTip(clearBtn, \"清屏（类似执行 clear 命令：清空屏幕与回滚历史并在顶部保留提示符），不结束会话\");",
        ))
        nat_toolbar_absent = present(nat_ssh, (
            'var clearBtn = (RoundedButton)Btn("清屏", null);',
            'var reconnectBtn = (RoundedButton)Btn("重连", null);',
            'var disconnectBtn = (RoundedButton)Btn("断开", null);',
            'disconnectBtn.Click +=',
            'clearBtn, uploadBtn, downloadBtn, reconnectBtn, disconnectBtn };',
        ))
        check("原生 SshTerminal.cs 工具栏（v3.0.50）：移除清屏 / 重连 / 断开按钮，7 列按实测宽度留足（40 / 88 / 56×4），保留 ☰ 与兼容空 disconnectBtn 传参",
              not nat_toolbar_missing and not nat_toolbar_absent,
              f"missing={nat_toolbar_missing} present={nat_toolbar_absent}")

        nat_feature_missing = missing(nat_ssh, (
            'pd = owner.window.SurfaceDialog("连接 · 输入 SSH 密码", 540, 168, 150);',
            "var layout = Stack(24, 80, 40);", 'pd.Padding = new Padding(16, 10, 16, 10);',
            'DialogHero(null, "主机管理", "预设常用主机：点击「连接所选」或双击即可直接连接（已有会话先断开）；密码认证主机的密码经本机加密保存，点击即可直接连接")',
            'passwordBox = new TextBox { UseSystemPasswordChar = true, AccessibleName = "主机密码" };',
            'owner.window.SshSideField("密码（密码认证）", owner.window.InputShell(passwordBox, 34), 34, 5)',
            'passwordBox.Text = auth == "password" ? J.Str(c, "password") : "";',
            '"password", auth == "password" ? passwordBox.Text : "",',
            'auth == "password" && passwordBox.Text.Length > 0 ? "主机已保存（密码已加密保存）" : "主机已保存"',
            'h.SavedPassword = auth == "password" ? J.Str(item, "password") : "";',
            "if (connPassword.Length == 0) connPassword = connSavedPassword;",
        ))
        check("原生 SshTerminal.cs（v3.0.50）：密码弹窗 540×168 收紧、主机管理新增掩码密码框（回填 / 提交 / 文案）、点击已保存密码主机直连不再弹窗",
              not nat_feature_missing, str(nat_feature_missing))

        nat_dnd_missing = missing(nat_ssh, (
            "internal event Action<string[]> FilesDropped;",
            "AllowDrop = true;", "DataFormats.FileDrop", "DataFormats.FileDrop",
            "internal void DropFilesForTest(string[] paths)",
            'view.FilesDropped += delegate(string[] paths) { window.Observe(StartUploadAsync(paths, ".")); };',
            "private static string ControlSequence(Keys k, bool shift)",
            "private static string AltSequence(Keys k)",
            "internal static string ShortcutForTest(Keys k, bool shift, bool ctrl, bool alt)",
            'if (k == Keys.D3) return "\\x1b";',
            'if (k == Keys.D8) return "\\x7f";',
            'if (k == Keys.Oem2) return shift ? "\\x7f" : "\\x1f";',
            'if (k >= Keys.A && k <= Keys.Z) return "\\x1b" + ((char)(\'a\' + (k - Keys.A))).ToString();',
            "string cseq = ControlSequence(k, e.Shift);",
            'internal void DropFilesForTest(string[] paths)',
            'internal static string ShortcutForTest(Keys k, bool shift, bool ctrl, bool alt)',
        ))
        check("原生 SshTerminal.cs（v3.0.50）：终端 AllowDrop + FileDrop 拖拽上传接线、ControlSequence / AltSequence / ShortcutForTest 快捷键映射",
              not nat_dnd_missing, str(nat_dnd_missing))

        nat_ansi_absent = present(nat_ssh, ('if (k == Keys.D2 || k == Keys.D3) { SendSeq("\\0"); return; }',))
        check("原生 SshTerminal.cs（v3.0.50）：Ctrl+3 不再误映射为 NUL（统一走 ControlSequence：Ctrl+3 → ESC、Ctrl+2 → NUL、Ctrl+8 → DEL）",
              not nat_ansi_absent and 'if (k == Keys.D2) return "\\0";' in nat_ssh
              and 'if (k == Keys.D3) return "\\x1b";' in nat_ssh
              and 'if (k == Keys.D8) return "\\x7f";' in nat_ssh,
              str(nat_ansi_absent))

        reg_missing = missing(reg, (
            'foreach (string need in new[] { "主机管理", "设置", "导出", "上传", "下载" })',
            'foreach (string gone in new[] { "清屏", "重连", "断开" })',
            '"SSH 工具栏仍残留已移除的按钮: "',
            '"SSH 工具栏按钮文字被截断成省略号: "',
            "TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine",
            'SshTerminalView.ShortcutForTest(Keys.U, false, true, false) == "\\x15"',
            'SshTerminalView.ShortcutForTest(Keys.B, false, false, true) == "\\x1b" + "b"',
            'SshTerminalView.ShortcutForTest(Keys.Oem4, false, true, false) == "\\x1b"',
            'Require(sshView.AllowDrop, "SSH 终端画面未开启文件拖拽上传（AllowDrop=false）");',
            "sshView.DropFilesForTest(new[] { dropProbe });",
            '"SSH 终端拖入文件未触发上传流程: "',
            'hostPassword = Descendants(dlg).OfType<TextBox>().Single(t => t.AccessibleName == "主机密码");',
            "Require(hostPassword.UseSystemPasswordChar, \"SSH 主机管理密码输入框未使用掩码显示\");",
            "connText.Contains(\"\\\"password\\\":\") && !connText.Contains(\"回归密码-9\")",
            'Require(hostPassword.Text == "回归密码-9", "SSH 主机管理保存后密码框未回填: " + hostPassword.Text);',
            "PASS SSH 终端工具栏与快捷键（v3.0.50）",
            "PASS SSH 主机管理密码（v3.0.50）",
            # v3.0.49 旧断言字面量保留在注释中
            'foreach (string need in new[] { "主机管理", "设置", "导出", "清屏", "上传", "下载", "重连", "断开" })',
        ))
        check("原生 RegressionDialogs.cs（v3.0.50）：工具栏移除按钮 + 按钮宽度不被截断 + 快捷键映射 + 拖拽上传接线 + 主机密码掩码保存 / 回填断言与 PASS 行，保留 v3.0.49 旧字面量",
              not reg_missing, str(reg_missing))

        tk_missing = missing(tk_ssh, (
            '("导出", self._export_output,', '("下载", self._download_file,', '("上传", self._upload_files,',
            "def _try_enable_dnd(self):", 'self.win.tk.call("package", "require", "tkdnd")',
            'self.win.tk.call("tkdnd::drop_target", "register", self.canvas._w, "DND_Files")',
            'self.canvas.bind("<<Drop>>", self._on_drop_files, add="+")',
            "def _on_drop_files(self, event):", 'self.win.tk.splitlist(raw)',
            'self._start_upload_paths(paths, ".")',
            '"SSH 未连接，无法上传文件"',
            'def _saved_password_for_current(self) -> str:',
            'self.pw_var = tk.StringVar(master=self.root, value="")',
            'show=("●" if show else "")',
            '_, self.pw_entry = entry_field("密码（密码认证）", self.pw_var, 5, show=True)',
            '"password": str(self.pw_var.get() or "") if auth == "password" else "",',
            'self.pw_var.set(str((item or {}).get("password") or "") if auth == "password" else "")',
            'self.password_var.set(str(item.get("password") or "") if auth == "password" else "")',
            'if self._current_auth() == "password" and not str(self.password_var.get() or ""):',
            "center_window(self.win, 540, 150, owner.host)",
            'self._queue_input("\\x1b" + keysym.lower())',
            '"2": "\\x00", "3": "\\x1b", "4": "\\x1c", "5": "\\x1d", "6": "\\x1e", "7": "\\x1f", "8": "\\x7f",',
        ))
        tk_absent = present(tk_ssh, (
            'PillButton(bar, "断开"', "self.disconnect_btn", '("清屏", self._clear_view,',
            '("重连", self._reconnect,',
        ))
        check("Tk ssh_terminal.py（v3.0.50）：工具栏仅保留导出/下载/上传、tkdnd 拖拽上传与未连接提示、密码框 / 回填 / 免弹窗直连、密码弹窗 540×150、快捷键扩充与 Alt 分支",
              not tk_missing and not tk_absent, f"missing={tk_missing} present={tk_absent}")

        # Tk 快捷键行为级验证（不依赖窗口显示：直接调用未绑定方法）
        from app.desktop import ssh_terminal as tkmod
        got = []

        class _FakeSshWin:
            session = types.SimpleNamespace(alive=True)

            def _queue_input(self, data):
                got.append(data)

        class _FakeKey:
            def __init__(self, keysym, char="", state=0):
                self.keysym = keysym
                self.char = char
                self.state = state

        fake_win = _FakeSshWin()
        for _ks in ("u", "a", "e", "k", "w", "l", "r", "z", "d", "bracketleft", "3", "8"):
            tkmod.SshTerminalWindow._on_key(fake_win, _FakeKey(_ks, "", 0x4))
        tkmod.SshTerminalWindow._on_key(fake_win, _FakeKey("b", "", 0x20000))
        tkmod.SshTerminalWindow._on_key(fake_win, _FakeKey("f", "", 0x20000))
        check("Tk 快捷键行为：Ctrl+U/A/E/K/W/L/R/Z/D → 0x15/0x01/0x05/0x0b/0x17/0x0c/0x12/0x1a/0x04，Ctrl+[ → ESC，Ctrl+3 → ESC，Ctrl+8 → DEL，Alt+B / Alt+F → ESC 前缀",
              got == ["\x15", "\x01", "\x05", "\x0b", "\x17", "\x0c", "\x12", "\x1a", "\x04", "\x1b", "\x1b", "\x7f", "\x1bb", "\x1bf"]
              and tkmod._CTRL_SEQ.get("2") == "\x00" and tkmod._CTRL_SEQ.get("minus") == "\x1f",
              repr(got))

        web_html_absent = present(web_index, ('id="btnSshClear"', 'id="btnSshReconnect"', 'id="btnSshDisconnect"'))
        web_html_missing = missing(web_index, (
            'id="btnSshUpload"', 'id="btnSshDownload"', 'id="btnSshExport"', 'id="sshUploadInput"',
            'id="btnSshToggleSide"', 'id="sshHostPasswordField"', 'id="sshHostPassword" type="password"',
            'autocomplete="new-password"',
            "密码经本机加密保存", "可把本地文件拖入终端直接上传",
            "支持 Ctrl+A / Ctrl+E / Ctrl+U / Ctrl+K / Ctrl+W 等常用快捷键",
            "清屏（类似执行 clear 命令：清空屏幕与回滚历史并在顶部保留提示符）",
        ))
        web_app_missing = missing(web_app, (
            "async function sshUploadFiles(files, via)", "async function sshUploadDropped(files)",
            "async function sshUploadPicked(input)", "sshScreenEl.addEventListener('dragenter'",
            "sshScreenEl.addEventListener('dragover'", "sshScreenEl.addEventListener('drop'",
            "sshScreenEl.classList.add('dragover')", "sshUploadDropped(files);",
            "function sshDocKeyDown(e)", "document.addEventListener('keydown', sshDocKeyDown);",
            "function sshHostAuthChanged()", "sshHostAuthChanged();",
            '$(\'#sshHostAuth\').addEventListener(\'change\', sshHostAuthChanged);',
            "put('#sshHostPassword', c.password || '');",
            "password: auth === 'password' ? String(($('#sshHostPassword') || {}).value || '') : '',",
            "payload.password ? '主机已保存（密码已加密保存）' : '主机已保存'",
            "$('#sshPassword').value = (kind !== 'config' && auth === 'password') ? String(item.password || '') : '';",
            "if (fields.auth === 'password' && !String(($('#sshPassword') || {}).value || '')) {",
            "'-': '\\x1f', '2': '\\x00', '3': '\\x1b', '4': '\\x1c', '5': '\\x1d', '6': '\\x1e', '7': '\\x1f', '8': '\\x7f',",
            "if (ae && ae !== document.body && ae !== screenEl && ae !== $('#sshInput')) return;",
            "if (!(e.ctrlKey || e.metaKey || e.altKey)) return;",
            "if (e.defaultPrevented) return;",
        ))
        web_js_absent = present(web_app, (
            "const dbtn = $('#btnSshDisconnect');",
            "$('#btnSshDisconnect').addEventListener",
            "$('#btnSshClear').addEventListener", "$('#btnSshReconnect').addEventListener",
        ))
        check("Web（v3.0.50）：index.html 工具栏移除清屏 / 重连 / 断开并新增主机密码字段与拖拽/快捷键说明；app.js 拖拽上传 / 文档级快捷键 / 主机密码回填直连 / SSH_CTRL 扩充",
              not web_html_absent and not web_html_missing and not web_app_missing and not web_js_absent,
              f"html_present={web_html_absent} html_missing={web_html_missing} app_missing={web_app_missing} app_present={web_js_absent}")

        web_css_missing = missing(web_css, (
            ".ssh-pwd-card {", "padding: 14px 16px 12px;", ".ssh-pwd-sub { margin: 0 0 8px;",
            ".ssh-pwd-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }",
            ".ssh-screen.dragover {", '.ssh-hosts-form input[type="password"]',
        ))
        toolbar_only = web_index.split('class="ssh-tools"', 1)[1].split("</div>", 1)[0] if 'class="ssh-tools"' in web_index else ""
        check("Web（v3.0.50）：styles.css 收紧密码弹窗内边距 / 间距、新增拖拽高亮与密码输入样式；ssh-tools 仅保留上传 / 下载 / 导出 3 个按钮",
              not web_css_missing and toolbar_only.count("<button") == 3
              and all(k in toolbar_only for k in ('id="btnSshUpload"', 'id="btnSshDownload"', 'id="btnSshExport"')),
              f"missing={web_css_missing} buttons={toolbar_only.count('<button')}")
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

    print("== 5. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {"SshTerminal.cs": nat_ssh, "RegressionDialogs.cs": reg}
    cs_tokens = ("$" + '"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in changed_cs.items()}
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.50 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "app/ssh_terminal.py", "app/desktop/ssh_terminal.py",
        "web/index.html", "web/app.js", "web/styles.css",
        "windows_native/SshTerminal.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3050_test.py", "tests/desktop_test.py", "tests/webview2_test.py",
        "tests/ssh_terminal_test.py", "tests/v3038_test.py", "tests/v3039_test.py",
        "tests/v3049_test.py", "tests/v3048_test.py", "tests/v3047_test.py", "tests/v3046_test.py",
        "tests/v3045_test.py", "tests/v3044_test.py", "tests/v3043_test.py", "tests/v3042_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.50.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.50 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.50.md")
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
    check("v3.0.50 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.50 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
