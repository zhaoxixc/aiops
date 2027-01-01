"""SSH 终端后端 / HTTP 接口 / 三端残留清理测试。

覆盖：VT 终端屏幕（ANSI 颜色 / 光标 / 宽字符 / 清屏 / 回滚历史 / 备用屏幕 / 调整大小）、
ssh 参数构造与连接配置（~/.ssh/config 解析、已保存连接密码经本机加密保存）、ConPTY 会话（输入/输出/密码自动应答/退出码/窗口调整）、
本地 HTTP 接口（/api/ssh/* 与旧远程桌面接口移除）以及三端（Web / Tk / 原生）远程桌面残留清理的静态检查。

用法: python tests/ssh_terminal_test.py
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

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_ssh_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_SSH_TEST_ALLOW_ARGV"] = "1"
os.environ.pop("ITEXE_SSH_EXE", None)

from app import ssh_terminal as st  # noqa: E402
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


def screen_text(snapshot):
    return "\n".join("".join(str(r[1]) for r in (ln.get("runs") or []))
                     for ln in (snapshot.get("lines") or []))


def row_runs(snapshot, idx=0):
    lines = snapshot.get("lines") or []
    return (lines[idx].get("runs") if idx < len(lines) else []) or []


def wait_plain(sess, needle, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        text = sess.plain_text()
        if needle in text:
            return text
        if not sess.alive and needle not in text:
            time.sleep(0.1)
        time.sleep(0.08)
    return sess.plain_text()


def wait_screen(sid, cursor, needle="", timeout=15.0):
    """长轮询读取直到出现 needle 或会话结束，返回 (最后 payload, 新 cursor)。"""
    deadline = time.time() + timeout
    cur = cursor
    last = {}
    while time.time() < deadline:
        d = st.read_session(sid, cursor=cur, wait=0.4)
        if not d.get("ok"):
            return d, cur
        last = d
        cur = int(d.get("cursor") or cur)
        sess = st.get_session(sid)
        text = sess.plain_text() if sess is not None else screen_text((d.get("screen") or {}))
        if needle and needle in text:
            return d, cur
        if not needle and (d.get("changed") or d.get("status") != "running"):
            return d, cur
        if d.get("status") != "running" and needle and needle not in text:
            continue
    return last, cur


def main():
    try:
        print("== 1. VT 终端屏幕模拟（颜色 / 光标 / 宽字符 / 清屏 / 历史 / 备用屏幕） ==")
        scr = st.TerminalScreen(cols=40, rows=8, history_limit=10)
        scr.feed("hello \x1b[31mred\x1b[0m world")
        snap = scr.snapshot()
        runs = row_runs(snap)
        check("ANSI 16 色：分段保留不同前景色，默认色恢复",
              len(runs) == 3 and runs[0][1] == "hello " and runs[1][1] == "red"
              and str(runs[1][2]).lower() != str(runs[0][2]).lower()
              and runs[2][1] == " world" and snap["cursor"] == [0, 15],
              str(runs))
        scr.feed("\r\n\x1b[38;5;196mX\x1b[48;2;1;2;3mY\x1b[0mZ")
        snap = scr.snapshot()
        runs = row_runs(snap, 1)
        check("256 色与真彩色：38;5;n / 48;2;r;g;b 解析正确",
              runs and runs[0][1] == "X" and runs[0][2] == "#ff0000"
              and len(runs) >= 2 and runs[1][1] == "Y" and runs[1][3] == "#010203"
              and runs[-1][1].endswith("Z"), str(runs))
        scr.feed("\r\n\x1b[31;1;4;7;9mR\x1b[0m")
        snap = scr.snapshot()
        runs = row_runs(snap, 2)
        flags = int(runs[0][4]) if runs else 0
        check("文本属性：加粗/下划线/删除线保留在 flags，反显通过交换前景背景色实现",
              bool(flags & st.FLAG_BOLD) and bool(flags & st.FLAG_UNDERLINE)
              and bool(flags & st.FLAG_STRIKE) and runs[0][2] == st.DEFAULT_BG
              and runs[0][3] == st.ANSI_16[1], str(runs))
        scr.feed("\r\n\x1b[2;3H\x1b[4D中A")
        snap = scr.snapshot()
        runs = row_runs(snap, 1)
        text = "".join(r[1] for r in runs)
        check("光标定位（CUP / 左移）与中文宽字符：占 2 列且快照 runs 正确",
              snap["cursor"] == [1, 3] and "中A" in text and st._runs_cells("中A") == 3,
              f"cursor={snap['cursor']} runs={runs}")
        scr.feed("\x1b[2J\x1b[H")
        snap = scr.snapshot()
        check("整屏清空（CSI 2J）后无残留文字", screen_text(snap).strip() == "", repr(screen_text(snap))[:100])

        hist = st.TerminalScreen(cols=20, rows=5, history_limit=4)
        for i in range(1, 13):
            hist.feed(f"line{i}\r\n")
        hist.feed("last")
        snap = hist.snapshot(include_history=True)
        hist_text = "\n".join("".join(r[1] for r in ln["runs"]) for ln in snap.get("history") or [])
        check("回滚历史：超出历史上限时保留最近 4 行，当前屏幕与历史分离",
              len(snap.get("history") or []) == 4 and "line5" in hist_text and "line1\n" not in hist_text
              and "last" in screen_text(snap) and snap.get("history_total") == len(hist.history),
              f"hist={hist_text!r} screen={screen_text(snap)!r}")
        check("take_scrolled 返回自上次读取以来滚出的行（含 runs）",
              len(hist.take_scrolled()) >= 1 and hist.take_scrolled() == [])

        alt = st.TerminalScreen(cols=30, rows=5)
        alt.feed("MAIN\x1b[?1049hALT\x1b[?1049l")
        snap = alt.snapshot()
        check("备用屏幕（?1049h/l）：全屏程序退出后恢复主屏幕内容",
              "MAIN" in screen_text(snap) and "ALT" not in screen_text(snap) and snap["alt"] is False,
              str(snap["lines"]))
        alt.feed("\x1b[?1049hALT2")
        check("进入备用屏幕后只显示备用屏幕内容", "ALT2" in screen_text(alt.snapshot()) and "MAIN" not in screen_text(alt.snapshot()))
        alt.feed("\x1b[?1049l")
        alt.feed("\x1b[?25l")
        snap = alt.snapshot()
        check("光标显示开关（?25l）生效", snap["cursor_visible"] is False and "MAIN" in screen_text(snap))
        alt.resize(50, 6)
        snap = alt.snapshot()
        check("resize 调整行列后快照尺寸同步", snap["cols"] == 50 and snap["rows"] == 6 and len(snap["lines"]) == 6)
        text_plain = st._strip_ansi("\x1b[32mOK\x1b[0m \x1b]0;title\x07done")
        check("_strip_ansi 去除 CSI/OSC 序列", text_plain == "OK done", repr(text_plain))

        print("== 2. 连接配置：~/.ssh/config 解析 / 参数构造 / 已保存连接 ==")
        cfg = Path(tempfile.mkdtemp(prefix="itexe_sshcfg_")) / "config"
        cfg.write_text(
            "# comment\n"
            "Host web-prod\n"
            "    HostName 10.0.0.8\n"
            "    User deploy\n"
            "    Port 2222\n"
            "    IdentityFile ~/.ssh/id_ed25519\n"
            "    ProxyJump bastion\n"
            "\n"
            "Host *\n"
            "    User nobody\n"
            "    ServerAliveInterval 30\n"
            "Host db-tunnel db-alias\n"
            "    HostName db.internal\n"
            "    User = dba\n"
            "Host qa host2\n"
            "    Hostname qa.local\n",
            encoding="utf-8")
        hosts = st.parse_ssh_config(cfg)
        by_alias = {h["alias"]: h for h in hosts}
        check("解析 ~/.ssh/config：读取 HostName / User / Port / IdentityFile / ProxyJump，忽略通配符 Host",
              list(by_alias.keys()) == ["web-prod", "db-tunnel", "qa"]
              and by_alias["web-prod"]["host"] == "10.0.0.8" and by_alias["web-prod"]["user"] == "deploy"
              and by_alias["web-prod"]["port"] == 2222 and by_alias["web-prod"]["proxy_jump"] == "bastion"
              and by_alias["web-prod"]["identity_file"].endswith("id_ed25519")
              and by_alias["db-tunnel"]["subtitle"] == "dba@db.internal"
              and by_alias["qa"]["host"] == "qa.local" and by_alias["qa"]["port"] == 22,
              str(hosts)[:300])
        check("不存在的配置文件返回空列表", st.parse_ssh_config(Path(tempfile.gettempdir()) / "itexe-no-such-ssh-config") == [])

        exe = str(ROOT / "tests" / "fake_ssh.py")
        argv_pw = st.build_ssh_argv("10.0.0.8", 2222, "deploy", "password", "", "secret-not-in-argv",
                                    True, "bastion", 100, 30, ssh_exe=exe)
        joined = " ".join(argv_pw)
        check("密码认证参数：-tt / -p / -l / StrictHostKeyChecking=accept-new / PubkeyAuthentication=no，密码绝不出现在命令行",
              argv_pw[0] == exe and "-tt" in argv_pw and "-p" in argv_pw and "2222" in argv_pw
              and "-l" in argv_pw and "deploy" in argv_pw and "StrictHostKeyChecking=accept-new" in argv_pw
              and "PubkeyAuthentication=no" in argv_pw and "-J" in argv_pw and "bastion" in argv_pw
              and argv_pw[-1] == "10.0.0.8" and "secret-not-in-argv" not in joined, joined)
        argv_ask = st.build_ssh_argv("h.example", 22, "", "agent", "", "", False, "", 100, 30, ssh_exe=exe)
        check("关闭「信任新主机」时使用 StrictHostKeyChecking=ask；Agent 认证保留默认身份顺序",
              "StrictHostKeyChecking=ask" in argv_ask and "-p" not in argv_ask and "-l" not in argv_ask
              and "PubkeyAuthentication=no" not in argv_ask, " ".join(argv_ask))
        keyfile = Path(tempfile.mkdtemp(prefix="itexe_key_")) / "id_test"
        keyfile.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\n", encoding="utf-8")
        argv_key = st.build_ssh_argv("h.example", 22, "u", "key", str(keyfile), "", True, "", 100, 30, ssh_exe=exe)
        check("私钥认证：-i 私钥路径 + IdentitiesOnly=yes",
              "-i" in argv_key and str(keyfile) in argv_key and "IdentitiesOnly=yes" in argv_key,
              " ".join(argv_key))
        bad = []
        for fn in (lambda: st.build_ssh_argv("", 22, ssh_exe=exe),
                   lambda: st.build_ssh_argv("-oProxyCommand=evil", 22, ssh_exe=exe),
                   lambda: st.build_ssh_argv("h", 70000, ssh_exe=exe),
                   lambda: st.build_ssh_argv("h", 22, auth="key", key_path=str(keyfile) + ".missing", ssh_exe=exe),
                   lambda: st.build_ssh_argv("h", 22, user="bad user", ssh_exe=exe)):
            try:
                fn()
            except (ValueError, FileNotFoundError):
                bad.append(True)
            else:
                bad.append(False)
        check("参数校验：空主机 / 以 - 开头的主机 / 端口越界 / 私钥不存在 / 非法用户名均被拒绝", all(bad), str(bad))

        saved = st.save_connection({"name": "生产 Web", "host": "10.0.0.8", "port": "2222", "user": "deploy",
                                    "auth": "password", "password": "P@ssw0rd-should-not-save", "trust_new": False,
                                    "key_path": "", "proxy_jump": ""})
        conn_text = st._connections_path().read_text(encoding="utf-8")
        # v3.0.50：密码认证主机的密码改为经本机加密（DPAPI）后保存，磁盘不含明文；list_connections 还原明文供直连/回填
        conn_disk_pw = str((json.loads(conn_text)[0] or {}).get("password") or "")
        check("保存连接：写入 ssh_connections.json（v3.0.50 密码加密保存且磁盘不含明文，读取时还原）",
              saved.get("id", "").startswith("ssh-") and saved.get("name") == "生产 Web"
              and saved.get("port") == 2222 and saved.get("trust_new") is False
              and "P@ssw0rd-should-not-save" not in conn_text
              and (conn_disk_pw.startswith("dpapi:v1:") or conn_disk_pw.startswith("plain:v1:"))
              and st.list_connections()[0].get("password") == "P@ssw0rd-should-not-save",
              conn_text[:240])
        updated = st.save_connection({"id": saved["id"], "name": "生产 Web 2", "host": "10.0.0.8", "port": 2222,
                                      "user": "deploy", "auth": "key", "key_path": str(keyfile), "trust_new": True})
        listed = st.list_connections()
        check("按 id 再次保存为更新同一条记录（不重复新增）",
              updated.get("id") == saved["id"] and len(listed) == 1 and listed[0]["name"] == "生产 Web 2"
              and listed[0]["auth"] == "key" and listed[0]["trust_new"] is True, str(listed))
        st.touch_connection(saved["id"])
        check("touch_connection 记录 last_used_at", bool(st.list_connections()[0].get("last_used_at")))
        log_dir_custom = Path(tempfile.mkdtemp(prefix="itexe_logdir_"))
        logged = st.save_connection({"name": "带日志连接", "host": "10.9.8.7", "port": "22", "user": "ops",
                                     "auth": "password", "password": "log-conn-secret", "trust_new": True,
                                     "save_log": True, "log_dir": str(log_dir_custom)})
        listed_log = [x for x in st.list_connections() if x.get("id") == logged.get("id")]
        log_conn_text = st._connections_path().read_text(encoding="utf-8")
        check("保存连接：save_log / log_dir 往返持久化且密码加密保存（磁盘不含明文，读取还原）",
              len(listed_log) == 1 and listed_log[0].get("save_log") is True
              and listed_log[0].get("log_dir") == str(log_dir_custom)
              and "log-conn-secret" not in log_conn_text and listed_log[0].get("password") == "log-conn-secret"
              and ("dpapi:v1:" in log_conn_text or "plain:v1:" in log_conn_text), str(listed_log)[:260])
        check("delete_connection 删除并返回 True，重复删除返回 False",
              st.delete_connection(saved["id"]) is True and st.delete_connection(logged["id"]) is True
              and st.delete_connection(saved["id"]) is False and st.list_connections() == [])
        try:
            st.save_connection({"host": "bad host name", "port": 22})
            rejected = False
        except ValueError:
            rejected = True
        check("保存连接拒绝非法主机名", rejected)
        info = st.status_info()
        check("status_info 返回 OpenSSH 可用状态、版本、已保存连接、config 主机列表与默认日志目录",
              info.get("ok") and isinstance(info.get("available"), bool) and "ssh_path" in info
              and isinstance(info.get("saved"), list) and isinstance(info.get("config_hosts"), list)
              and isinstance(info.get("keys"), list) and info.get("home")
              and Path(str(info.get("log_dir") or "")) == DATA_DIR / "ssh_logs"
              and isinstance(info.get("settings"), dict), str(info)[:260])

        # v3.0.29：SSH 终端设置（data/ssh_settings.json）与主机分组/备注
        defaults = st.get_settings()
        check("SSH 设置默认值：字号 13 / 默认不保存日志 / 默认信任新主机 / 允许模型执行命令 / 最大 12 轮",
              defaults.get("font_size") == 13 and defaults.get("default_save_log") is False
              and defaults.get("default_log_dir") == "" and defaults.get("trust_new") is True
              and defaults.get("ai_exec_enabled") is True and defaults.get("ai_max_rounds") == 12,
              str(defaults))
        saved_set = st.save_settings({"font_size": 99, "default_save_log": True, "default_log_dir": str(DATA_DIR / "my_logs"),
                                      "trust_new": False, "ai_exec_enabled": False, "ai_max_rounds": 0})
        settings_file = DATA_DIR / "ssh_settings.json"
        settings_on_disk = json.loads(settings_file.read_text(encoding="utf-8")) if settings_file.exists() else {}
        check("save_settings 钳制取值范围（字号 10-20、轮数 1-30）并写入 ssh_settings.json",
              saved_set.get("font_size") == 20 and saved_set.get("ai_max_rounds") == 1
              and saved_set.get("default_save_log") is True and saved_set.get("trust_new") is False
              and saved_set.get("ai_exec_enabled") is False
              and settings_on_disk.get("font_size") == 20 and settings_on_disk.get("ai_max_rounds") == 1,
              f"{saved_set} disk={settings_on_disk}")
        check("status_info().settings 反映最新已保存设置",
              st.status_info().get("settings", {}).get("font_size") == 20
              and st.status_info().get("settings", {}).get("ai_exec_enabled") is False)
        reset_set = st.save_settings({"font_size": 13, "default_save_log": False, "default_log_dir": "",
                                      "trust_new": True, "ai_exec_enabled": True, "ai_max_rounds": 12})
        check("save_settings 可恢复默认设置", reset_set == defaults, str(reset_set))

        # v3.0.30：SSH 主机分组（host_groups 存入 ssh_settings.json，不进 get_settings() 返回值）
        check("status_info 返回 host_groups 列表", isinstance(info.get("host_groups"), list), str(info.get("host_groups")))
        g_created = st.create_host_group(" 研发组 ")
        check("create_host_group 写入 ssh_settings.json 的 host_groups 并去重，get_settings() 不新增 host_groups 字段",
              g_created == ["研发组"] and "host_groups" not in st.get_settings()
              and json.loads(settings_file.read_text(encoding="utf-8")).get("host_groups") == ["研发组"]
              and st.status_info().get("host_groups") == ["研发组"], str(g_created))
        try:
            st.create_host_group("   ")
            empty_group_rejected = False
        except ValueError:
            empty_group_rejected = True
        check("create_host_group 空名被拒绝；同名忽略",
              empty_group_rejected and st.create_host_group("研发组") == ["研发组"])
        st.save_settings({"font_size": 15})
        check("save_settings 保留已有 host_groups 不丢失",
              st.get_settings().get("font_size") == 15 and st._stored_host_groups() == ["研发组"])
        st.save_settings({"font_size": 13})
        gc = st.save_connection({"name": "分组测试主机", "group": "研发组", "host": "10.11.12.13", "port": "22",
                                 "user": "ops", "auth": "password"})
        st.save_connection({"name": "隐式分组主机", "group": "临时组", "host": "10.11.12.14", "port": "22",
                            "user": "ops", "auth": "password"})
        check("list_host_groups 合并显式分组与连接中出现的分组（按出现顺序去重）",
              st.list_host_groups() == ["研发组", "临时组"], str(st.list_host_groups()))
        st.rename_host_group("研发组", "运维组")
        gc_now = next((x for x in st.list_connections() if x.get("id") == gc["id"]), {})
        check("rename_host_group 重命名分组并同步更新连接的分组字段",
              st.list_host_groups() == ["运维组", "临时组"] and gc_now.get("group") == "运维组"
              and st._stored_host_groups() == ["运维组"], str(gc_now))
        st.rename_host_group("运维组", "临时组")
        gc_merged = next((x for x in st.list_connections() if x.get("id") == gc["id"]), {})
        check("rename_host_group 新名已存在时合并分组（组内主机并入目标分组）",
              st.list_host_groups() == ["临时组"] and gc_merged.get("group") == "临时组",
              f"{st.list_host_groups()} {gc_merged.get('group')}")
        st.delete_host_group("临时组")
        gc_after = next((x for x in st.list_connections() if x.get("id") == gc["id"]), {})
        check("delete_host_group 删除分组并保留组内主机（主机改为未分组）",
              st.list_host_groups() == [] and gc_after.get("group") == "" and len(st.list_connections()) == 2,
              f"{st.list_host_groups()} {gc_after}")
        for _gc in st.list_connections():
            st.delete_connection(_gc["id"])
        check("清理分组测试连接后 host_groups 仍为空", st.list_connections() == [] and st.list_host_groups() == [])

        grouped = st.save_connection({"name": "分组主机", "group": " 机房A ", "note": " 备注-中文 ",
                                      "host": "10.7.7.7", "port": "22", "user": "ops", "auth": "password"})
        group_listed = [x for x in st.list_connections() if x.get("id") == grouped.get("id")]
        check("保存连接支持可选 group（≤60）与 note（≤200）字段往返持久化",
              len(group_listed) == 1 and group_listed[0].get("group") == "机房A"
              and group_listed[0].get("note") == "备注-中文", str(group_listed)[:240])
        long_conn = st.save_connection({"id": grouped["id"], "name": "分组主机", "group": "G" * 80,
                                        "note": "N" * 260, "host": "10.7.7.7", "port": "22",
                                        "user": "ops", "auth": "password"})
        check("group / note 超长自动截断（60 / 200 字符）",
              len(long_conn.get("group") or "") == 60 and len(long_conn.get("note") or "") == 200,
              f"group={len(long_conn.get('group') or '')} note={len(long_conn.get('note') or '')}")
        st.delete_connection(grouped["id"])

        print("== 3. SSH 会话（ConPTY）：输入输出 / 宽字符 / 调整窗口 / 退出码 / 密码应答 ==")
        argv = [sys.executable, "-u", str(FAKE), "-p", "2222", "-l", "demo", "127.0.0.1"]
        sess = st.open_session({"host": "127.0.0.1", "port": 2222, "user": "demo", "auth": "password",
                                "cols": 90, "rows": 22, "name": "本地假 SSH", "_argv": argv})
        sid = sess.id
        text0 = wait_plain(sess, "Connected to demo@127.0.0.1 (port 2222)")
        if "fake$" not in text0:
            text0 = wait_plain(sess, "fake$", timeout=8.0)
        check("会话启动并读取到连接横幅与提示符（ConPTY 伪终端）",
              "Connected to demo@127.0.0.1 (port 2222)" in text0 and "fake$" in text0
              and sess.info().get("transport") in ("conpty", "pipe"), f"transport={sess.info().get('transport')} text={text0!r}")
        d0 = st.read_session(sid, cursor=0, wait=0.3)
        check("read(cursor=0) 返回完整屏幕快照（含 runs 颜色与光标）与历史字段",
              d0.get("ok") and d0.get("reset") is True and isinstance(d0.get("screen"), dict)
              and d0["screen"].get("lines") and any(int(r[4] or 0) & st.FLAG_BOLD
                                                    for ln in d0["screen"]["lines"] for r in (ln.get("runs") or []))
              and "history" in d0["screen"], str(d0)[:200])
        cur = int(d0.get("cursor") or 0)
        check("send_input 发送命令并回显", st.send_input(sid, "hello\r").get("ok") is True)
        d1, cur = wait_screen(sid, cur, "GOT:hello")
        check("长轮询增量读取到命令回显 GOT:hello", d1.get("ok") and d1.get("changed") is True
              and "GOT:hello" in sess.plain_text(), str(d1)[:200])
        st.send_input(sid, "wide\r")
        text_w = wait_plain(sess, "中文宽字符 OK")
        check("中文宽字符输出正确解码并渲染", "中文宽字符 OK" in text_w, repr(text_w[-120:]))
        st.send_input(sid, "color\r")
        wait_plain(sess, "BOLD-UNDER")
        st.send_input(sid, "clear\r")
        deadline = time.time() + 8
        cleared = False
        while time.time() < deadline:
            pt = sess.plain_text()
            if "GOT:color" not in pt and "fake$" in pt:
                cleared = True
                break
            time.sleep(0.08)
        check("clear 清屏后画面被清空且会话仍在运行", cleared and sess.alive, repr(sess.plain_text()[:160]))
        d_clear, cur = wait_screen(sid, cur, "", timeout=2)
        rz = st.resize_session(sid, 120, 32)
        di = st.read_session(sid, cursor=cur, wait=0.4)
        check("resize_session 调整伪终端与屏幕尺寸", rz.get("ok") and rz.get("cols") == 120 and rz.get("rows") == 32
              and di.get("cols") == 120 and di.get("rows") == 32, f"{rz} {di.get('cols')}x{di.get('rows')}")
        cur = int(di.get("cursor") or cur)
        st.send_input(sid, "exit\r")
        d_end, cur = wait_screen(sid, cur, "BYE", timeout=15)
        deadline = time.time() + 10
        while time.time() < deadline and sess.status == "running":
            time.sleep(0.1)
        info_end = sess.info()
        check("exit 后进程退出：状态 exited、退出码 0、alive=False，输出保留 BYE",
              info_end.get("status") == "exited" and info_end.get("exit_code") == 0
              and info_end.get("alive") is False and "BYE" in sess.plain_text(), str(info_end))
        closed = st.close_session(sid)
        d_gone = st.read_session(sid, cursor=cur, wait=0.1)
        check("close_session 清理会话，之后 read 返回 closed 错误",
              closed.get("ok") and closed.get("closed") is True and d_gone.get("ok") is False
              and d_gone.get("closed") is True, f"{closed} {d_gone}")

        # 密码自动应答：远端出现 password 提示时仅自动写入一次
        pw = "pa ss-密码"
        pw_sess = st.open_session({"host": "127.0.0.1", "port": 22, "user": "demo", "auth": "password",
                                   "password": pw, "cols": 80, "rows": 16,
                                   "_argv": [sys.executable, "-u", str(FAKE), "--password", pw, "demo@host"]})
        pw_text = wait_plain(pw_sess, "LOGIN-OK", timeout=15)
        check("密码自动应答：出现 password 提示时自动写入（含中文与空格），远端登录成功且密码不回显在命令行",
              "LOGIN-OK" in pw_text and "Connected to demo@host" in pw_text
              and pw_sess.info().get("status") in ("running", "exited"), repr(pw_text[-200:]))
        st.close_session(pw_sess.id)

        print("== 3.5 自动保存终端日志：文件名 <主机IP>-<时间戳>.log / 内容 / BOM 与 CRLF / 默认目录 ==")
        import re as _re
        check("默认日志目录为 DATA_DIR/ssh_logs，主机名安全化与文件名格式正确",
              st.default_log_dir() == DATA_DIR / "ssh_logs"
              and st._safe_log_host(' 10.0.0.8:/bad*host\\x ') == "10.0.0.8_bad_host_x"
              and st._safe_log_host("") == "ssh")
        name_probe_dir = Path(tempfile.mkdtemp(prefix="itexe_logname_"))
        p1 = st._new_log_path(name_probe_dir, "192.168.80.38")
        p1.write_text("x", encoding="utf-8")
        p2 = st._new_log_path(name_probe_dir, "192.168.80.38")
        check("日志文件名为 <被连接IP>-YYYYMMDD-HHMMSS.log，同秒重复连接自动追加序号",
              bool(_re.fullmatch(r"192\.168\.80\.38-\d{8}-\d{6}\.log", p1.name))
              and p2.name == p1.stem + "-2.log", f"{p1.name} | {p2.name}")
        logs_dir = Path(tempfile.mkdtemp(prefix="itexe_sshlogs_"))
        log_sess = st.open_session({"host": "127.0.0.1", "port": 2222, "user": "demo", "auth": "password",
                                    "cols": 90, "rows": 22, "name": "日志测试",
                                    "save_log": True, "log_dir": str(logs_dir),
                                    "_argv": argv})
        log_info = log_sess.info()
        log_path = Path(str(log_info.get("log_path") or ""))
        check("开启自动保存：open 返回 save_log / log_dir / log_path，日志文件位于指定目录且命名为 IP-时间戳.log",
              log_info.get("save_log") is True and Path(str(log_info.get("log_dir") or "")) == logs_dir
              and log_path.parent == logs_dir and bool(_re.fullmatch(r"127\.0\.0\.1-\d{8}-\d{6}\.log", log_path.name))
              and log_path.exists(), f"{log_info} exists={log_path.exists()}")
        wait_plain(log_sess, "Connected to demo@127.0.0.1", timeout=15)
        st.send_input(log_sess.id, "log-check 中文\r")
        wait_plain(log_sess, "GOT:log-check", timeout=15)
        d_log = log_sess.read(cursor=0, wait=0.2)
        st.close_session(log_sess.id)
        raw_log = log_path.read_bytes()
        log_text = raw_log.decode("utf-8-sig")
        check("日志内容为终端纯文本快照（含连接横幅与命令回显），UTF-8 BOM + CRLF，退出/关闭后仍保留",
              d_log.get("log_path") == str(log_path) and "Connected to demo@127.0.0.1" in log_text
              and "GOT:log-check" in log_text and raw_log.startswith(b"\xef\xbb\xbf")
              and b"\r\n" in raw_log and b"\n" not in raw_log.replace(b"\r\n", b""), repr(log_text[-240:]))
        pw_log_dir = Path(tempfile.mkdtemp(prefix="itexe_sshlogs_pw_"))
        pw_log = "log-pw-should-not-appear"
        pw_log_sess = st.open_session({"host": "127.0.0.1", "port": 22, "user": "demo", "auth": "password",
                                       "password": pw_log, "cols": 80, "rows": 16, "save_log": True,
                                       "log_dir": str(pw_log_dir),
                                       "_argv": [sys.executable, "-u", str(FAKE), "--password", pw_log, "demo@host"]})
        wait_plain(pw_log_sess, "LOGIN-OK", timeout=15)
        pw_log_path = Path(str(pw_log_sess.info().get("log_path") or ""))
        pw_log_sess.read(cursor=0, wait=0.2)
        st.close_session(pw_log_sess.id)
        pw_text = pw_log_path.read_text(encoding="utf-8-sig")
        check("日志中不包含 SSH 密码（自动应答的密码仅用于输入，不写入日志文件）",
              "LOGIN-OK" in pw_text and pw_log not in pw_text, pw_text[:200])
        default_sess = st.open_session({"host": "127.0.0.1", "port": 22, "user": "demo", "auth": "password",
                                        "cols": 80, "rows": 16, "save_log": True, "log_dir": "",
                                        "_argv": [sys.executable, "-u", str(FAKE), "demo@127.0.0.1"]})
        default_path = Path(str(default_sess.info().get("log_path") or ""))
        check("未填写日志目录时自动使用默认目录 DATA_DIR/ssh_logs",
              default_path.parent == DATA_DIR / "ssh_logs"
              and bool(_re.fullmatch(r"127\.0\.0\.1-\d{8}-\d{6}\.log", default_path.name)), str(default_path))
        st.close_session(default_sess.id)
        bad_log_dir = Path(tempfile.mkdtemp(prefix="itexe_sshlogs_bad_")) / "not-a-dir.txt"
        bad_log_dir.write_text("x", encoding="utf-8")
        bad_log_err = ""
        try:
            st.open_session({"host": "127.0.0.1", "port": 22, "auth": "password", "save_log": True,
                             "log_dir": str(bad_log_dir), "_argv": argv})
        except ValueError as exc:
            bad_log_err = str(exc)
        check("日志目录不可用时明确拒绝并提示中文错误（不会导致会话半启动）",
              "无法创建 SSH 日志文件" in bad_log_err, bad_log_err)
        off_sess = st.open_session({"host": "127.0.0.1", "port": 22, "user": "demo", "auth": "password",
                                    "cols": 80, "rows": 16, "save_log": False, "_argv": argv})
        off_info = off_sess.info()
        check("未勾选自动保存时不创建日志文件，log_path 为空",
              off_info.get("save_log") is False and off_info.get("log_path") == "", str(off_info))
        st.close_session(off_sess.id)

        print("== 3.6 命令执行协议（run_command）与模型工具安全 ==")
        from app import ssh_agent
        rc_logs = Path(tempfile.mkdtemp(prefix="itexe_rc_logs_"))
        rc_sess = st.open_session({"host": "127.0.0.1", "port": 2222, "user": "demo", "auth": "password",
                                   "cols": 100, "rows": 30, "name": "命令协议测试", "_argv": argv,
                                   "save_log": True, "log_dir": str(rc_logs)})
        wait_plain(rc_sess, "fake$", timeout=15)
        r_echo = rc_sess.run_command("echo HELLO-中文", timeout=15)
        check("run_command：通过起止标记定位输出，剥离命令回显与结束标记，保留中文输出",
              r_echo.get("ok") and r_echo.get("output") == "HELLO-中文" and r_echo.get("timed_out") is False
              and "echo HELLO" not in str(r_echo.get("output")), str(r_echo))
        # v3.0.34：run_command on_output 实时回调（命令执行中途多次收到增量文本）
        _stream_parts = []
        r_slow = rc_sess.run_command("slowprint", timeout=20, on_output=lambda t: _stream_parts.append(str(t)))
        check("run_command on_output 实时回调：命令执行中途收到不含完整结果的部分输出，结束后返回完整输出",
              r_slow.get("ok") and "SLOW-1" in str(r_slow.get("output") or "") and "SLOW-3" in str(r_slow.get("output") or "")
              and len(_stream_parts) >= 1
              and any("SLOW-1" in p and "SLOW-3" not in p for p in _stream_parts)
              and all("__EB" not in p and "__EE" not in p for p in _stream_parts),
              f"parts={_stream_parts} res={str(r_slow)[:200]}")
        r_rz = rc_sess.run_command("command -v rz", timeout=15)
        check("run_command：command -v rz 不存在时返回空输出（无报错、无回显残留）",
              r_rz.get("ok") and r_rz.get("output") == "" and r_rz.get("timed_out") is False, str(r_rz))
        r_inst = rc_sess.run_command("apt-get install -y rz", timeout=20)
        check("run_command：apt-get install -y rz 输出 INSTALL-RZ-OK（模拟安装成功）",
              r_inst.get("ok") and "INSTALL-RZ-OK" in str(r_inst.get("output") or "")
              and "apt-get" not in str(r_inst.get("output") or ""), str(r_inst))
        r_to = rc_sess.run_command("sleep 6", timeout=5)
        check("run_command：超过 timeout 时发送 Ctrl+C 并标记 timed_out=True",
              r_to.get("timed_out") is True and r_to.get("ok") is False, str(r_to))
        time.sleep(1.2)
        r_after = rc_sess.run_command("echo AFTER-TIMEOUT", timeout=15)
        check("超时中断后会话仍可继续执行命令", r_after.get("ok") and "AFTER-TIMEOUT" in str(r_after.get("output")), str(r_after))
        # v3.0.30：run_command 把起止标记保留在影子屏幕，真实可见屏幕/回滚历史/日志中不出现 __EB...__/__EE...__
        r_vis = rc_sess.run_command("echo VISIBLE-OK-中文", timeout=15)
        vis_text = rc_sess.plain_text()
        with rc_sess.cond:
            vis_hist_text = screen_text(rc_sess.screen.snapshot(include_history=True))
        check("run_command 起止标记不显示在终端可见画面与回滚历史中，命令输出仍正常可见",
              r_vis.get("ok") and r_vis.get("output") == "VISIBLE-OK-中文"
              and "VISIBLE-OK-中文" in vis_text
              and "__EB" not in vis_text and "__EE" not in vis_text and "echo __EB" not in vis_text
              and "__EB" not in vis_hist_text and "__EE" not in vis_hist_text, vis_text[-260:])
        # v3.0.37：长命令折行回显 / 命令未结束时 echo __EE 输入回显提前插队时，捕获输出与流式增量都不得残留回显或内部标记
        _tty_parts = []
        _long_cmd = "ttyecho-test alpha beta gamma delta alpha beta gamma delta alpha beta gamma delta"
        r_tty = rc_sess.run_command(_long_cmd, timeout=20, on_output=lambda t: _tty_parts.append(str(t)))
        check("run_command 长命令折行回显与 echo __EE 提前回显不进入捕获输出/流式增量（仅保留真实输出）",
              r_tty.get("ok") and r_tty.get("output") == "TTY-OUT-1\nTTY-OUT-2"
              and any("TTY-OUT-1" in p for p in _tty_parts)
              and all("__EB" not in p and "__EE" not in p and "echo __E" not in p
                      and "ttyecho-test" not in p and "alpha beta gamma" not in p for p in _tty_parts),
              f"res={str(r_tty)[:300]} parts={_tty_parts}")
        check("_strip_echo_lines：折行边界落在空格上（行尾空格被裁剪、下一行片段以空白衔接）仍完整剥离命令回显",
              st.SshSession._strip_echo_lines([
                  "fake$ ttyecho-test alpha beta gamma", "delta alpha beta gamma",
                  "delta alpha beta gamma delta", "TTY-OUT-1",
              ], _long_cmd) == ["TTY-OUT-1"])
        _long_prompt_echo = st.SshSession._strip_echo_lines([
            "user@very-long-hostname.example.com:/var/log/journal$ journalctl -b",
            "-o short-precise --no-pager", "OUT-REAL",
        ], "journalctl -b -o short-precise --no-pager")
        check("_strip_echo_lines：长提示符（首行仅回显少量命令）仍正确识别；输出行恰好等于命令前缀/后缀时不误删",
              _long_prompt_echo == ["OUT-REAL"]
              and st.SshSession._strip_echo_lines(["echo"], "echo echo") == ["echo"]
              and st.SshSession._strip_echo_lines(["user@host:~$ hi", "say hi"], "hi") == ["say hi"],
              f"cases={_long_prompt_echo}")
        _marker_lines_cleaned = st.SshSession._strip_marker_echo_lines(
            ["echo __EEa44793__", "user@host:~$ echo __EEa44793__", "real-out echo __EEa44793__",
             "System|Graphical Interface", "real-out"], ["a44793"])
        _mts = st.TerminalScreen(80, 6)
        _mts.feed("user@host:~$ echo __EEa44793__\r\n")
        check("_strip_marker_echo_lines / 可见屏幕清理：任意位置的内部标记回显（带提示符/与输出同行/折行残留）都被清除",
              _marker_lines_cleaned == ["real-out", "System|Graphical Interface", "real-out"]
              and st.TerminalScreen._is_internal_marker_row(_mts.grid[0], ["a44793"])
              and not st.TerminalScreen._is_internal_marker_row(_mts.grid[1], ["a44793"]),
              f"cleaned={_marker_lines_cleaned}")
        # 等待提示符输出到达并完成内部标记行清理后再关闭会话（否则结束标记行可能仍位于光标行、来不及被清理就写入最终日志）
        _marker_wait = time.time() + 4
        while time.time() < _marker_wait and ("__EE" in rc_sess.plain_text() or "__EB" in rc_sess.plain_text()):
            time.sleep(0.05)
        st.close_session(rc_sess.id)
        rc_log_files = sorted(rc_logs.glob("127.0.0.1-*.log"))
        _deadline = time.time() + 6
        while time.time() < _deadline:
            if rc_log_files and rc_log_files[0].exists():
                try:
                    if "VISIBLE-OK-中文" in rc_log_files[0].read_text(encoding="utf-8-sig", errors="replace"):
                        break
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(0.15)
        rc_log_text = rc_log_files[0].read_text(encoding="utf-8-sig", errors="replace") if rc_log_files and rc_log_files[0].exists() else ""
        check("自动保存的终端日志不含 __EB/__EE 起止标记，仍包含正常输出（UTF-8 BOM）",
              bool(rc_log_files) and rc_log_files[0].read_bytes().startswith(b"\xef\xbb\xbf")
              and "VISIBLE-OK-中文" in rc_log_text and "__EB" not in rc_log_text and "__EE" not in rc_log_text,
              rc_log_text[-240:])

        blocked_cmds = ("rm -rf /", "mkfs.ext4 /dev/sda1", "dd if=/dev/zero of=/dev/sda",
                        "shutdown -h now", "reboot", "init 0", "format c:", "diskpart",
                        ":(){ :|:& };:")
        blocked_flags = [bool(ssh_agent.blocked_reason(c)) for c in blocked_cmds]
        allowed_cmds = ("command -v rz", "apt-get install -y rz", "uname -a", "cat /etc/os-release", "echo ok")
        allowed_flags = [ssh_agent.blocked_reason(c) for c in allowed_cmds]
        check("ssh_agent.blocked_reason：拦截 rm -rf /、mkfs、dd 写盘、关机重启、fork 炸弹等高风险命令，放行常规检查/安装命令",
              all(blocked_flags) and not any(allowed_flags), f"blocked={blocked_flags} allowed={allowed_flags}")
        check("ssh_agent 暴露 ssh_exec / ssh_read_screen / ssh_send_input 三个工具且命令长度上限为 8000",
              [t["function"]["name"] for t in ssh_agent.SSH_TOOLS] == ["ssh_exec", "ssh_read_screen", "ssh_send_input"]
              and ssh_agent.MAX_COMMAND_CHARS == 8000 and ssh_agent.MAX_ROUND_LIMIT == 30)

        print("== 4. 本地 HTTP 接口：/api/ssh/*（旧 /api/remote/desktop/* 已移除） ==")
        httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_port}"

        def req(method, path, body=None, timeout=30):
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

        try:
            st_http, status_api = req("GET", "/api/ssh/status")
            check("GET /api/ssh/status 返回可用性 / 版本 / 已保存连接 / config 主机 / host_groups / 私钥列表 / SSH 设置",
                  st_http == 200 and status_api.get("ok") and "available" in status_api
                  and isinstance(status_api.get("saved"), list) and isinstance(status_api.get("config_hosts"), list)
                  and isinstance(status_api.get("host_groups"), list)
                  and isinstance(status_api.get("keys"), list) and isinstance(status_api.get("settings"), dict),
                  str(status_api)[:200])

            st_getset, getset_api = req("GET", "/api/ssh/settings")
            check("GET /api/ssh/settings 返回 SSH 终端设置默认值",
                  st_getset == 200 and getset_api.get("ok") and getset_api["settings"].get("font_size") == 13
                  and getset_api["settings"].get("ai_exec_enabled") is True
                  and getset_api["settings"].get("ai_max_rounds") == 12, str(getset_api))
            st_setset, setset_api = req("POST", "/api/ssh/settings", {
                "font_size": 17, "default_save_log": True, "default_log_dir": "D:\\sshlogs",
                "trust_new": False, "ai_exec_enabled": True, "ai_max_rounds": 7})
            settings_disk = json.loads((DATA_DIR / "ssh_settings.json").read_text(encoding="utf-8"))
            check("POST /api/ssh/settings 保存设置并持久化到 ssh_settings.json",
                  st_setset == 200 and setset_api.get("ok") and setset_api["settings"].get("font_size") == 17
                  and setset_api["settings"].get("default_save_log") is True
                  and setset_api["settings"].get("default_log_dir") == "D:\\sshlogs"
                  and setset_api["settings"].get("trust_new") is False and setset_api["settings"].get("ai_max_rounds") == 7
                  and settings_disk.get("font_size") == 17 and settings_disk.get("ai_max_rounds") == 7,
                  f"{st_setset} {setset_api} {settings_disk}")
            req("POST", "/api/ssh/settings", {"font_size": 13, "default_save_log": False, "default_log_dir": "",
                                              "trust_new": True, "ai_exec_enabled": True, "ai_max_rounds": 12})

            st_save, saved_api = req("POST", "/api/ssh/connections/save", {
                "name": "HTTP 连接", "group": "研发", "note": "HTTP 备注", "host": "10.1.2.3", "port": 2200, "user": "ops",
                "auth": "password", "password": "do-not-store", "trust_new": True})
            conn_file = st._connections_path().read_text(encoding="utf-8")
            st_del, del_api = req("POST", "/api/ssh/connections/delete", {"id": saved_api["connection"]["id"]})
            check("POST /api/ssh/connections/save|delete 保存与删除连接（含主机管理 group/note；v3.0.50 密码加密保存且响应可回填）",
                  st_save == 200 and saved_api.get("ok") and saved_api["connection"]["host"] == "10.1.2.3"
                  and saved_api["connection"].get("group") == "研发" and saved_api["connection"].get("note") == "HTTP 备注"
                  and saved_api["connection"].get("password") == "do-not-store"
                  and "do-not-store" not in conn_file
                  and ("dpapi:v1:" in conn_file or "plain:v1:" in conn_file)
                  and st_del == 200 and del_api.get("removed") is True,
                  f"{st_save} {saved_api} {del_api}")

            # v3.0.30：POST /api/ssh/groups（create / rename / delete）
            st_gc, gc_api = req("POST", "/api/ssh/groups", {"action": "create", "name": "HTTP 分组"})
            st_gs, gs_api = req("GET", "/api/ssh/status")
            check("POST /api/ssh/groups create 新建分组并持久化（响应含 groups/saved，status.host_groups 同步）",
                  st_gc == 200 and gc_api.get("ok") and gc_api.get("groups") == ["HTTP 分组"]
                  and isinstance(gc_api.get("saved"), list)
                  and (gs_api.get("host_groups") or []) == ["HTTP 分组"], f"{gc_api} {gs_api.get('host_groups')}")
            st_gc2, gc2_api = req("POST", "/api/ssh/groups", {"action": "create", "name": "第二分组"})
            st_gr, gr_api = req("POST", "/api/ssh/groups", {"action": "rename", "old_name": "HTTP 分组", "new_name": "重命名分组"})
            check("POST /api/ssh/groups rename 重命名分组并返回最新 groups",
                  st_gr == 200 and gr_api.get("ok") and gr_api.get("groups") == ["重命名分组", "第二分组"],
                  str(gr_api))
            st_gd, gd_api = req("POST", "/api/ssh/groups", {"action": "delete", "name": "第二分组"})
            st_gb, gb_api = req("POST", "/api/ssh/groups", {"action": "create", "name": "  "})
            st_gb2, gb2_api = req("POST", "/api/ssh/groups", {"action": "bogus", "name": "x"})
            check("POST /api/ssh/groups delete 删除分组；空名/未知 action 返回 400 与中文错误",
                  st_gd == 200 and gd_api.get("ok") and gd_api.get("groups") == ["重命名分组"]
                  and st_gb == 400 and gb_api.get("ok") is False and "分组" in str(gb_api.get("error"))
                  and st_gb2 == 400 and gb2_api.get("ok") is False, f"{gd_api} {gb_api} {gb2_api}")
            req("POST", "/api/ssh/groups", {"action": "delete", "name": "重命名分组"})

            st_bad, bad_api = req("POST", "/api/ssh/open", {"host": ""})
            check("POST /api/ssh/open 空主机返回 400 与中文提示",
                  st_bad == 400 and bad_api.get("ok") is False and "主机" in str(bad_api.get("error")), str(bad_api))

            http_argv = [sys.executable, "-u", str(FAKE), "-l", "demo", "127.0.0.1"]
            http_logs = Path(tempfile.mkdtemp(prefix="itexe_sshlogs_http_"))
            st_open, open_api = req("POST", "/api/ssh/open", {
                "host": "127.0.0.1", "port": 22, "user": "demo", "auth": "password",
                "cols": 80, "rows": 20, "name": "HTTP 假 SSH", "_argv": http_argv,
                "save_log": True, "log_dir": str(http_logs)})
            sid = (open_api.get("session") or {}).get("id")
            http_log_path = Path(str((open_api.get("session") or {}).get("log_path") or ""))
            check("POST /api/ssh/open 打开 SSH 会话并返回会话信息（含 save_log / log_path）",
                  st_open == 200 and open_api.get("ok") and sid and open_api["session"].get("alive") is True
                  and open_api["session"].get("cols") == 80 and open_api["session"].get("save_log") is True
                  and http_log_path.parent == http_logs and http_log_path.exists(), str(open_api)[:300])

            st_r, d = req("GET", f"/api/ssh/read?id={sid}&cursor=0&wait=0.5")
            scr_r = d.get("screen") or {}
            check("GET /api/ssh/read 首次返回 reset 快照（screen.lines[].runs + history）",
                  st_r == 200 and d.get("ok") and d.get("reset") is True and isinstance(scr_r.get("lines"), list)
                  and "history" in scr_r and isinstance(d.get("cursor"), int) and d["cursor"] > 0, str(d)[:200])
            cur = int(d.get("cursor") or 0)
            deadline = time.time() + 12
            ready = False
            while time.time() < deadline:
                r2s, d2 = req("GET", f"/api/ssh/read?id={sid}&cursor={cur}&wait=0.6")
                cur = int(d2.get("cursor") or cur)
                r3s, d3 = req("GET", f"/api/ssh/read?id={sid}&cursor=0&wait=0.2")
                txt = screen_text(d3.get("screen") or {})
                if "fake$" in txt and "Connected" in txt:
                    ready = True
                    break
            check("GET /api/ssh/read 可读取到连接横幅与提示符", ready, txt[:200])

            st_i, in_api = req("POST", "/api/ssh/input", {"id": sid, "data": "http-hello\r"})
            deadline = time.time() + 12
            got = ""
            while time.time() < deadline:
                rs, dd = req("GET", f"/api/ssh/read?id={sid}&cursor=0&wait=0.2")
                got = screen_text(dd.get("screen") or {})
                if "GOT:http-hello" in got:
                    break
                time.sleep(0.1)
            check("POST /api/ssh/input 发送输入，随后 read 返回增量并看到回显 GOT:http-hello",
                  st_i == 200 and in_api.get("ok") is True and "GOT:http-hello" in got, f"{st_i} {in_api} {got[:160]!r}")
            st_z, z_api = req("POST", "/api/ssh/resize", {"id": sid, "cols": 100, "rows": 28})
            check("POST /api/ssh/resize 调整窗口尺寸", st_z == 200 and z_api.get("ok") and z_api.get("cols") == 100
                  and z_api.get("rows") == 28, str(z_api))
            st_i2, in2 = req("POST", "/api/ssh/input", {"id": sid, "data": ""})
            st_missing, miss = req("POST", "/api/ssh/input", {"data": "x"})
            check("POST /api/ssh/input 空数据可接受，缺少会话 id 返回 400",
                  st_i2 == 200 and st_missing == 400 and miss.get("ok") is False, f"{st_i2}/{st_missing}")
            st_c, c_api = req("POST", "/api/ssh/close", {"id": sid})
            st_r2, r_gone = req("GET", f"/api/ssh/read?id={sid}&cursor={cur}&wait=0.1")
            check("POST /api/ssh/close 关闭会话；随后 read 返回 404 closed",
                  st_c == 200 and c_api.get("ok") and c_api.get("closed") is True
                  and st_r2 == 404 and r_gone.get("closed") is True, f"{st_c} {st_r2} {r_gone}")
            http_log_text = http_log_path.read_text(encoding="utf-8-sig") if http_log_path.exists() else ""
            check("HTTP 会话关闭后日志已落盘：包含连接横幅与 GOT:http-hello 回显，且不包含密码字段",
                  "Connected" in http_log_text and "GOT:http-hello" in http_log_text
                  and "password" not in http_log_text.lower(), repr(http_log_text[-200:]))

            # ---- SSH AI 助手：模型工具调用 / 设置开关 / 互斥与停止
            import http.server as _httpserver
            if str(ROOT / "tests") not in sys.path:
                sys.path.insert(0, str(ROOT / "tests"))
            import mock_llm  # noqa: E402
            from app import state as _state
            mock_srv = _httpserver.ThreadingHTTPServer(("127.0.0.1", 0), mock_llm.Handler)
            threading.Thread(target=mock_srv.serve_forever, daemon=True).start()
            mock_port = mock_srv.server_port
            ai_sid = None
            try:
                _state.update_config({"llm": {"base_url": f"http://127.0.0.1:{mock_port}/v1", "api_key": "mock-key", "model": "mock-model"}})
                st_ai0, ai0 = req("POST", "/api/ssh/ai", {"id": "no-such-session", "text": "x"})
                st_ai1, ai1 = req("POST", "/api/ssh/ai", {"text": "x"})
                check("POST /api/ssh/ai 参数与会话校验：缺少 id 返回 400，会话不存在返回 ok=False 与中文错误",
                      st_ai0 == 200 and ai0.get("ok") is False and "不存在" in str(ai0.get("error"))
                      and st_ai1 == 400 and ai1.get("ok") is False, f"{st_ai0} {ai0} {st_ai1} {ai1}")
                req("POST", "/api/ssh/settings", {"ai_exec_enabled": False})
                st_open2, open2 = req("POST", "/api/ssh/open", {
                    "host": "127.0.0.1", "port": 22, "user": "demo", "auth": "password", "cols": 90, "rows": 24,
                    "name": "AI 测试假 SSH", "_argv": http_argv})
                ai_sid = (open2.get("session") or {}).get("id")
                _sess_ai = st.get_session(ai_sid)
                wait_plain(_sess_ai, "fake$", timeout=15)
                st_off, off_ai = req("POST", "/api/ssh/ai", {"id": ai_sid, "text": "随便执行点命令"}, timeout=30)
                check("设置中关闭「允许模型执行命令」后 /api/ssh/ai 拒绝执行并提示在 SSH 终端「设置」开启",
                      st_off == 200 and off_ai.get("ok") is False and "允许模型执行命令" in str(off_ai.get("error"))
                      and not off_ai.get("steps"), str(off_ai))
                req("POST", "/api/ssh/settings", {"ai_exec_enabled": True})
                st_on, on_ai = req("POST", "/api/ssh/ai", {
                    "id": ai_sid, "text": "查看一下是否有 rz 命令，如果没有，就帮我安装一下。",
                    "request_id": "http-ai-ok-1"}, timeout=60)
                steps_ai = on_ai.get("steps") or []
                check("POST /api/ssh/ai 端到端：模型调用 ssh_exec 在当前会话执行 echo ITEXE-AI-OK，返回步骤/输出/最终回答与 request_id",
                      st_on == 200 and on_ai.get("ok") is True and len(steps_ai) == 1
                      and steps_ai[0].get("tool") == "ssh_exec" and steps_ai[0].get("command") == "echo ITEXE-AI-OK"
                      and steps_ai[0].get("ok") is True and "ITEXE-AI-OK" in str(steps_ai[0].get("output"))
                      and "ITEXE-AI-OK" in str(on_ai.get("answer"))
                      and on_ai.get("session_id") == ai_sid and on_ai.get("request_id") == "http-ai-ok-1"
                      and int(on_ai.get("rounds") or 0) >= 1, str(on_ai)[:400])
                _sess_ai = st.get_session(ai_sid)
                check("AI 执行命令的输出实时出现在同一 SSH 会话终端画面中",
                      "ITEXE-AI-OK" in _sess_ai.plain_text(), repr(_sess_ai.plain_text()[-200:]))

                # ---- v3.0.34：ssh_agent.iter_task_events 事件顺序（reasoning/delta/answer_reset/step_start/step_output/step/done）
                _orig_stream_round = getattr(ssh_agent, "_stream_round", None)
                _orig_exec_events = getattr(ssh_agent, "_exec_tool_events", None)
                _round_no = {"n": 0}

                def _fake_stream_round(cfg_, messages_, tools_, llm_session_, cancel_check_, sink_):
                    _round_no["n"] += 1
                    if _round_no["n"] == 1:
                        yield {"type": "reasoning", "text": "先检查"}
                        yield {"type": "delta", "text": "我先执行命令看看"}
                        sink_["delta"].append("我先执行命令看看")
                        return {"role": "assistant", "content": "", "tool_calls": [{
                            "id": "c1", "type": "function",
                            "function": {"name": "ssh_exec", "arguments": "{\"command\": \"echo STREAM-OK\"}"}}]}
                    yield {"type": "reasoning", "text": "整理结果"}
                    yield {"type": "delta", "text": "**完成**：STREAM-OK"}
                    sink_["delta"].append("**完成**：STREAM-OK")
                    return {"role": "assistant", "content": "**完成**：STREAM-OK"}

                def _fake_exec_events(sess_, name_, args_, settings_, cancel_check_, index_):
                    yield {"type": "step_output", "index": index_, "output": "STREAM-"}
                    yield {"type": "step_output", "index": index_, "output": "STREAM-OK"}
                    step_ = {"tool": name_, "command": "echo STREAM-OK", "ok": True, "output": "STREAM-OK",
                             "error": "", "duration_ms": 10, "timed_out": False, "blocked": False}
                    return (step_, {"ok": True, "output": "STREAM-OK"})

                ssh_agent._stream_round = _fake_stream_round
                ssh_agent._exec_tool_events = _fake_exec_events
                try:
                    _evs = list(ssh_agent.iter_task_events(ai_sid, "测试流式事件顺序", request_id="unit-events-1"))
                finally:
                    if _orig_stream_round is not None:
                        ssh_agent._stream_round = _orig_stream_round
                    if _orig_exec_events is not None:
                        ssh_agent._exec_tool_events = _orig_exec_events
                _types = [str(e.get("type") or "") for e in _evs]
                _done_res = (_evs[-1].get("result") or {}) if _evs and _evs[-1].get("type") == "done" else {}
                _step_evs = [e for e in _evs if e.get("type") == "step_output"]
                _step_done = [e for e in _evs if e.get("type") == "step"]
                check("ssh_agent.iter_task_events：依次产出 reasoning / delta / answer_reset / step_start / step_output(实时) / step，最终固定 done 且 result 含推理/回答/步骤",
                      _types == ["reasoning", "delta", "answer_reset", "step_start", "step_output", "step_output",
                                 "step", "reasoning", "delta", "done"]
                      and _step_done and (_step_done[0].get("step") or {}).get("output") == "STREAM-OK"
                      and _step_evs[0].get("output") == "STREAM-"
                      and _done_res.get("ok") is True and _done_res.get("answer") == "**完成**：STREAM-OK"
                      and _done_res.get("reasoning") == "先检查整理结果"
                      and len(_done_res.get("steps") or []) == 1 and _done_res.get("steps")[0].get("command") == "echo STREAM-OK"
                      and _done_res.get("request_id") == "unit-events-1",
                      f"types={_types} done={str(_done_res)[:240]}")

                # ---- v3.0.34：POST /api/ssh/ai/stream（SSE 流式）
                def req_sse(path, body, timeout=60):
                    _data = json.dumps(body).encode("utf-8")
                    _r = urllib.request.Request(base + path, data=_data, method="POST",
                                                headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(_r, timeout=timeout) as _resp:
                        _ctype = _resp.headers.get("Content-Type", "")
                        _raw = _resp.read().decode("utf-8", "replace")
                    _evs2 = []
                    for _block in _raw.replace("\r\n", "\n").split("\n\n"):
                        _lines = [ln for ln in _block.split("\n") if ln.startswith("data:")]
                        if _lines:
                            try:
                                _evs2.append(json.loads("\n".join(ln[5:].strip() for ln in _lines)))
                            except Exception:  # noqa: BLE001
                                pass
                    return _resp.status, _ctype, _raw, _evs2

                st_ss0, _ss0 = req("POST", "/api/ssh/ai/stream", {"id": "no-such-session", "text": "x"})
                st_ss1, _ss1 = req("POST", "/api/ssh/ai/stream", {"id": ai_sid, "text": ""})
                check("POST /api/ssh/ai/stream 参数校验：缺少任务文本返回 400；会话不存在以 SSE done(ok=False) 返回中文错误",
                      st_ss1 == 400 and isinstance(_ss1, dict) and _ss1.get("ok") is False
                      and st_ss0 == 200 and isinstance(_ss0, str)
                      and "event: done" in _ss0 and '"ok": false' in _ss0 and "不存在" in _ss0,
                      f"{st_ss0}/{str(_ss0)[:160]} {st_ss1}/{str(_ss1)[:160]}")

                st_sse, ctype_sse, raw_sse, evs_sse = req_sse(
                    "/api/ssh/ai/stream",
                    {"id": ai_sid, "text": "查看一下是否有 rz 命令，如果没有，就帮我安装一下。",
                     "request_id": "http-ai-stream-1"}, timeout=60)
                types_sse = [str(e.get("type") or "") for e in evs_sse]
                done_sse = [e for e in evs_sse if e.get("type") == "done"]
                res_sse = (done_sse[-1].get("result") or {}) if done_sse else {}
                steps_sse = res_sse.get("steps") or []
                check("POST /api/ssh/ai/stream 端到端 SSE：text/event-stream + 逐事件 event:/data:，推送 step_start/step_output/step/delta 与唯一结尾 done（步骤/输出/回答/request_id）",
                      st_sse == 200 and "text/event-stream" in ctype_sse
                      and "event: done" in raw_sse and "event: step_start" in raw_sse and "event: step" in raw_sse
                      and types_sse.count("done") == 1 and types_sse[-1] == "done"
                      and "step_start" in types_sse and "step_output" in types_sse and "step" in types_sse
                      and "delta" in types_sse
                      and res_sse.get("ok") is True and len(steps_sse) == 1
                      and steps_sse[0].get("command") == "echo ITEXE-AI-OK"
                      and "ITEXE-AI-OK" in str(steps_sse[0].get("output"))
                      and "ITEXE-AI-OK" in str(res_sse.get("answer"))
                      and res_sse.get("request_id") == "http-ai-stream-1" and res_sse.get("session_id") == ai_sid,
                      f"st={st_sse} ct={ctype_sse} types={types_sse} res={str(res_sse)[:260]}")

                # SSE 与旧 /api/ssh/ai 共用全局互斥锁与 /api/ssh/ai/stop：慢流式任务返回 409 ssh_ai_busy，stop 后 done.cancelled=True
                _orig_iter_events = ssh_agent.iter_task_events
                _stream_started = threading.Event()

                def _slow_events(sid_, text_, cancel_check=None, request_id="", max_rounds=None):
                    _stream_started.set()
                    yield {"type": "reasoning", "text": "正在分析"}
                    _dl = time.time() + 15
                    while time.time() < _dl:
                        if cancel_check and cancel_check():
                            yield {"type": "done", "result": {
                                "ok": False, "answer": "", "steps": [], "rounds": 0, "cancelled": True, "error": "已停止",
                                "session_id": sid_, "request_id": request_id, "reasoning": "正在分析"}}
                            return
                        time.sleep(0.02)
                    yield {"type": "done", "result": {
                        "ok": True, "answer": "late", "steps": [], "rounds": 0, "cancelled": False, "error": "",
                        "session_id": sid_, "request_id": request_id, "reasoning": "正在分析"}}

                ssh_agent.iter_task_events = _slow_events
                try:
                    _sse_holder = {}

                    def _call_slow_stream():
                        _sse_holder["r"] = req_sse("/api/ssh/ai/stream", {
                            "id": ai_sid, "text": "慢流式任务", "request_id": "stream-stop-1"}, timeout=30)

                    _th2 = threading.Thread(target=_call_slow_stream, daemon=True)
                    _th2.start()
                    _stream_started.wait(4)
                    time.sleep(0.15)
                    _busy2_code, _busy2 = req("POST", "/api/ssh/ai/stream", {"id": ai_sid, "text": "抢锁"}, timeout=10)
                    _busy_old_code, _busy_old = req("POST", "/api/ssh/ai", {"id": ai_sid, "text": "抢锁旧接口"}, timeout=10)
                    _stop2_code, _stop2 = req("POST", "/api/ssh/ai/stop", {"request_id": "stream-stop-1"}, timeout=10)
                    _th2.join(10)
                    _s2, _c2, _raw2, _evs2 = _sse_holder.get("r", (0, "", "", []))
                    _done2 = [e for e in _evs2 if e.get("type") == "done"]
                    _res2 = (_done2[-1].get("result") or {}) if _done2 else {}
                    check("POST /api/ssh/ai/stream 与旧 /api/ssh/ai 共用全局互斥（并发 409 ssh_ai_busy）且 /api/ssh/ai/stop 可取消：SSE 输出 reasoning + done(cancelled=True)",
                          _busy2_code == 409 and isinstance(_busy2, dict) and _busy2.get("code") == "ssh_ai_busy"
                          and _busy_old_code == 409 and isinstance(_busy_old, dict) and _busy_old.get("code") == "ssh_ai_busy"
                          and _stop2_code == 200 and _stop2.get("stopped") == 1
                          and _s2 == 200 and "text/event-stream" in _c2
                          and [str(e.get("type") or "") for e in _evs2] == ["reasoning", "done"]
                          and _res2.get("cancelled") is True and _res2.get("ok") is False,
                          f"busy={_busy2_code}/{str(_busy2)[:80]} old={_busy_old_code}/{str(_busy_old)[:80]} stop={_stop2_code}/{_stop2} sse={_s2} evs={str(_evs2)[:200]}")
                finally:
                    ssh_agent.iter_task_events = _orig_iter_events

                orig_run_task = ssh_agent.run_task
                started_ev = threading.Event()

                def slow_task(sid_, text_, cancel_check=None, request_id="", on_step=None):
                    started_ev.set()
                    deadline = time.time() + 15
                    while time.time() < deadline:
                        if cancel_check and cancel_check():
                            return {"ok": False, "answer": "", "steps": [], "rounds": 0, "cancelled": True,
                                    "error": "已停止", "session_id": sid_, "request_id": request_id}
                        time.sleep(0.02)
                    return {"ok": True, "answer": "late", "steps": [], "rounds": 0, "cancelled": False,
                            "error": "", "session_id": sid_, "request_id": request_id}

                ssh_agent.run_task = slow_task
                try:
                    res_holder = {}

                    def _call_slow():
                        res_holder["r"] = req("POST", "/api/ssh/ai", {"id": ai_sid, "text": "慢任务", "request_id": "stop-req-1"}, timeout=30)

                    th = threading.Thread(target=_call_slow, daemon=True)
                    th.start()
                    started_ev.wait(4)
                    busy_code, busy_body = req("POST", "/api/ssh/ai", {"id": ai_sid, "text": "第二个任务"}, timeout=10)
                    stop_code, stop_body = req("POST", "/api/ssh/ai/stop", {"request_id": "stop-req-1"}, timeout=10)
                    th.join(10)
                    sr_code, sr_body = res_holder.get("r", (0, {}))
                    check("全局仅允许 1 个 AI 任务：并发请求返回 409 ssh_ai_busy；/api/ssh/ai/stop 取消运行中的任务",
                          busy_code == 409 and busy_body.get("code") == "ssh_ai_busy"
                          and stop_code == 200 and stop_body.get("ok") and stop_body.get("stopped") == 1
                          and sr_code == 200 and sr_body.get("cancelled") is True,
                          f"busy={busy_code}/{busy_body} stop={stop_code}/{stop_body} res={sr_code}/{sr_body}")
                finally:
                    ssh_agent.run_task = orig_run_task
                req("POST", "/api/ssh/settings", {"font_size": 13, "default_save_log": False, "default_log_dir": "",
                                                  "trust_new": True, "ai_exec_enabled": True, "ai_max_rounds": 12})
            finally:
                if ai_sid:
                    try:
                        req("POST", "/api/ssh/close", {"id": ai_sid})
                    except Exception:  # noqa: BLE001
                        pass
                mock_srv.shutdown()
                mock_srv.server_close()

            gone = []
            for method, path, body in (
                ("POST", "/api/remote/desktop/capture", {"device_id": "local"}),
                ("POST", "/api/remote/desktop/stream", {"device_id": "local"}),
                ("POST", "/api/remote/desktop/input", {"device_id": "local", "events": []}),
                ("GET", "/api/remote/desktop/capture", None),
                ("GET", "/api/remote/desktop/stream", None),
            ):
                code, _payload = req(method, path, body)
                gone.append(code == 404)
            check("旧远程桌面接口（capture / stream / input）全部移除（返回 404）", all(gone), str(gone))

            check("已无遗留桌面会话：close_all_sessions 后管理器计数为 0",
                  st.manager().count() == 0 or (st.close_all_sessions() or st.manager().count() == 0))
        finally:
            st.close_all_sessions()
            httpd.shutdown()
            httpd.server_close()

        print(f"\n全部通过：{passed} 项检查")
    finally:
        try:
            st.close_all_sessions()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
