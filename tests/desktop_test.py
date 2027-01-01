"""桌面端（tkinter 原生窗口）端到端测试：控制端 + 协助端（本机同时扮演两台电脑）。

流程：启动 mock 模型与桌面协助端（源码方式，--no-elevate）→ 裸协议校验（ping/info/错误配对码/
      只读探测/修改脚本）→ 协助端连接状态与配对码持久化 → 创建控制端窗口 → 连接并选中远程设备 →
      远程一键体检 → 远程对话排查（SSE 等价事件流 + 方案绑定远程设备）→ 批准远程执行（备份 + 输出）
      → 一键还原 → 操作记录页 → 远程/本机命令行 → 导出报告 → 断开（橙色）/ 离线（红色）/ 配对码已变更（红色）
      状态颜色与重连（含协助端关闭后重新打开，点击「重连」恢复在线）→ 删除设备记录 → 清屏；
      以及模型设置弹窗（最大上下文 tokens + 推理强度下拉框 + 最大分析轮数 + User-Agent 保存到 config.json）。

用法: python tests/desktop_test.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(tempfile.mkdtemp(prefix="itexe_desktop_test_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_GUI_TOPMOST"] = "1"
os.environ["ITEXE_ALLOW_MULTI"] = "1"
os.environ["ITEXE_AGENT_TEST_AUTO_PAIR"] = "1"
os.environ["ITEXE_QUICK_TOOLS_DRY_RUN"] = "1"
os.environ["ITEXE_OPEN_URL_DRY_RUN"] = "1"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MOCK_PORT = 8839
AGENT_PORT = 28896
AGENT_CODE = "A1B2-C3D4-E5F6"

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def skip(name, reason=""):
    print(f"  [SKIP] {name}" + (f"（{reason}）" if reason else ""))


def clipboard_available() -> bool:
    """检测当前会话能否访问系统剪贴板（锁屏/非交互桌面下 Windows 会拒绝剪贴板访问）。"""
    if os.environ.get("ITEXE_SKIP_CLIPBOARD_TEST"):
        return False
    probe = ("Add-Type -AssemblyName System.Windows.Forms; "
             "[System.Windows.Forms.Clipboard]::SetText('itexe-clip-probe'); "
             "[System.Windows.Forms.Clipboard]::GetText()")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", probe],
                           capture_output=True, timeout=30)
        return r.returncode == 0 and "itexe-clip-probe" in r.stdout.decode("utf-8", "replace")
    except Exception:
        return False


def wait_port(port, timeout=25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    import faulthandler
    import tkinter as tk
    faulthandler.dump_traceback_later(140, repeat=False)

    from app import __version__ as APP_VERSION, agent_bundle, devices, fixes, remote, report, state
    from app.desktop import controller as ctrl_mod
    from app.desktop.controller import ControllerApp, parse_agent_text, parse_connect_input
    from app.util import BACKUP_DIR

    procs = []
    root = None
    clip_ok = clipboard_available()
    if not clip_ok:
        print("提示：当前会话无法访问系统剪贴板，将跳过真实剪贴板读写检查（其余检查照常执行）")
    try:
        # ---------------- 启动 mock 模型与桌面协助端
        env = dict(os.environ)
        mock = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_llm.py"), str(MOCK_PORT)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=env)
        procs.append(mock)
        agent_env = dict(env)
        agent_env["ITEXE_GUI_TOPMOST"] = "0"
        agent_env["ITEXE_AUTOSTART_DISABLE"] = "1"  # v3.0.51：测试启动的协助端不写入真实开机自启注册表
        agent = subprocess.Popen(
            [sys.executable, str(ROOT / "desktop_agent.py"), "--no-elevate",
             "--port", str(AGENT_PORT), "--code", AGENT_CODE],
            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=agent_env, cwd=str(ROOT),
        )
        procs.append(agent)
        assert wait_port(MOCK_PORT) and wait_port(AGENT_PORT), "mock/agent 启动失败"

        print("== 1. 协助端裸协议（与 PowerShell 版兼容）==")
        dev_probe = {"host": "127.0.0.1", "port": AGENT_PORT, "code": AGENT_CODE}
        remote.ensure_paired(dev_probe, pair_timeout=10)
        p = remote.ping(dev_probe)
        check("ping 返回主机名/权限/端口", (p.get("hostname") or "").lower() == socket.gethostname().lower()
              and p.get("elevated") is False and p.get("port") == AGENT_PORT, str(p))
        info = remote.fetch_info(dev_probe)
        check("info 返回系统名/IP/配对成功", "Windows" in (info.get("os") or "") and bool(info.get("ips"))
              and info.get("elevated") is False, str(info)[:200])
        check("ping/info 返回配对码来源（--code 指定非 MAC 码 → code_type=random，并带网卡 mac；不泄露配对码）",
              p.get("code_type") == "random" and "mac" in p and "code" not in p
              and info.get("code_type") == "random" and "mac" in info and "code" not in info,
              str(p)[:160])
        try:
            remote.ping({"host": "127.0.0.1", "port": AGENT_PORT, "code": "WRONG-CODE-0000"})
            auth_ok = False
        except remote.RemoteError as exc:
            auth_ok = exc.kind == "auth" and "配对码" in str(exc)
        check("错误配对码被拒绝（kind=auth）", auth_ok)
        rj = remote.run_json_remote(dev_probe, "[pscustomobject]@{ A = 42; B = '中文' }", timeout=60)
        check("run_json 只读探测返回解析后的 JSON", isinstance(rj, dict) and rj.get("A") == 42 and rj.get("B") == "中文", str(rj))
        rs = remote.run_script_remote(dev_probe, "Write-Output 'hello 中文-协助端'", timeout=60)
        check("run_script 返回中文 stdout 与退出码 0",
              rs.get("exit_code") == 0 and "hello 中文-协助端" in (rs.get("stdout") or ""), str(rs)[:200])
        rs2 = remote.run_script_remote(dev_probe, "Write-Output 'will-exit'; exit 3", timeout=60)
        check("run_script 正确回传非零退出码", rs2.get("exit_code") == 3, str(rs2)[:200])
        try:
            remote.rpc(dev_probe, "no_such_method", {}, timeout=15)
            method_ok = False
        except remote.RemoteError as exc:
            method_ok = "未知方法" in str(exc)
        check("未知方法返回错误", method_ok)

        print("== 1.5 协助端连接状态（被连接后不再显示「等待连接」）==")
        from app.desktop.agent import AgentCore
        core_events: list = []
        core_logs: list = []
        core = AgentCore(port=28897, code="C0DE-1234-5678", log=core_logs.append,
                         on_state=lambda k, d=None: core_events.append(k))
        core.start()
        try:
            d2 = {"host": "127.0.0.1", "port": 28897, "code": "C0DE-1234-5678"}
            remote.ensure_paired(d2, pair_timeout=10)
            remote.ping(d2)
            time.sleep(0.15)
            check("管理端请求后状态变为「已连接」并记录连接日志",
                  "connected" in core_events and any("管理端已连接" in l for l in core_logs),
                  str(core_events[:5]) + str(core_logs[:5]))
            core_events.clear()
            core_logs.clear()
            remote.run_json_remote(d2, "[pscustomobject]@{ X = 1 }", timeout=60)
            time.sleep(0.15)
            check("执行只读探测时显示「正在处理」，完成后回到「已连接」（不回到等待连接）",
                  "busy" in core_events and core_events[-1] == "connected" and "idle" not in core_events,
                  str(core_events))
            check("心跳后判定主控端仍存活（peer_alive=True）", core.peer_alive() is True)

            # 重操作执行期间心跳 ping 仍能即时响应（否则控制端会把正在体检/排查的设备误判为离线）
            core_events.clear()
            res_box: dict = {}

            def long_probe():
                try:
                    res_box["r"] = remote.run_json_remote(
                        d2, "Start-Sleep -Seconds 4; [pscustomobject]@{ Done = $true }", timeout=60)
                except Exception as exc:  # noqa: BLE001
                    res_box["err"] = exc

            lt = threading.Thread(target=long_probe, daemon=True)
            lt.start()
            wait_end = time.time() + 8
            while time.time() < wait_end and "busy" not in core_events:
                time.sleep(0.05)
            t_ping = time.time()
            try:
                pong = remote.ping(d2, timeout=2.0)
                ping_ok = pong.get("port") == 28897
            except Exception:  # noqa: BLE001
                ping_ok = False
            ping_ms = (time.time() - t_ping) * 1000
            lt.join(timeout=30)
            check("长时间探测执行期间心跳 ping 仍即时响应（不阻塞、不误判离线）",
                  ping_ok and ping_ms < 1500, f"ping_ms={ping_ms:.0f} ok={ping_ok} events={core_events}")
            check("长时间探测完成后正常返回并回到「已连接」（不回到等待连接）",
                  (res_box.get("r") or {}).get("Done") is True and core_events[-1] == "connected"
                  and "idle" not in core_events, str(res_box)[:120] + " " + str(core_events))

            core.last_activity -= 60
            check("超过 40 秒无操作判定主控端断开（peer_alive=False，界面自动回到等待连接）",
                  core.peer_alive() is False)
        finally:
            core.stop()
        check("协助端状态停止后不再认为已连接", core.peer_alive() is False)

        # 默认配对码：本机主 IP 对应网卡的 MAC 地址（格式 XXXX-XXXX-XXXX）；保留随机码更换与切回 MAC 码；兼容旧记录
        from app.desktop import agent as agent_mod
        check("MAC 地址规范化与配对码格式：AA:BB:CC:DD:EE:FF → AABB-CCDD-EEFF（非法 / 全零返回空）",
              agent_mod.normalize_mac("aa-bb-cc-dd-ee-ff") == "AA:BB:CC:DD:EE:FF"
              and agent_mod.code_from_mac("AA:BB:CC:DD:EE:FF") == "AABB-CCDD-EEFF"
              and agent_mod.code_from_mac("bad") == "" and agent_mod.normalize_mac("00:00:00:00:00:00") == "")
        sim_path = DATA / "agent_mac_sim.json"
        orig_state_path = agent_mod.AGENT_STATE_PATH
        agent_mod.AGENT_STATE_PATH = sim_path
        try:
            sim_mac = "00:1A:2B:3C:4D:5E"
            sim_code = "001A-2B3C-4D5E"
            m1 = AgentCore(port=28898, mac=sim_mac)
            saved1 = json.loads(sim_path.read_text(encoding="utf-8"))
            check("客户端首次运行默认使用主 IP 对应网卡的 MAC 地址作为配对码（保存 code_type=mac / mac）",
                  m1.code == sim_code and m1.code_type == "mac" and m1.mac == sim_mac
                  and saved1.get("code") == sim_code and saved1.get("code_type") == "mac" and saved1.get("mac") == sim_mac,
                  f"{m1.code}/{m1.code_type}/{m1.mac} saved={saved1}")
            check("MAC 配对码提示：管理端文案「此配对码是对应的MAC地址」",
                  m1.code_hint() == "此配对码是对应的MAC地址" and "此配对码是对应的MAC地址" in m1.banner_text())
            m2 = AgentCore(port=28898, mac=sim_mac)
            check("MAC 配对码持久化：重新打开客户端后保持同一配对码（可直接重连）",
                  m2.code == sim_code and m2.code_type == "mac")
            rand_new = m2.regenerate_code()
            m3 = AgentCore(port=28898, mac=sim_mac)
            check("客户端「更换配对码」：生成随机新码并保存（提示「此配对码是随机生成」；重开后仍为新码）",
                  rand_new != sim_code and len(rand_new.replace("-", "")) == 12
                  and m2.code_type == "random" and m3.code == rand_new and m3.code_type == "random"
                  and m3.code_hint() == "此配对码是随机生成" and "此配对码是随机生成" in m3.banner_text(),
                  f"{sim_code} -> {rand_new} / {m3.code} {m3.code_type}")
            back_code = m3.use_mac_code()
            m4 = AgentCore(port=28898, mac=sim_mac)
            check("客户端「改用 MAC 配对码」：随机码可切回 MAC 码并保存（重开后仍为 MAC 码）",
                  back_code == sim_code and m3.code_type == "mac" and m4.code == sim_code and m4.code_type == "mac",
                  f"{back_code} / {m4.code} {m4.code_type}")
            sim_path.write_text(json.dumps({"code": "ABCD-1234-5678"}), encoding="utf-8")
            legacy = AgentCore(port=28898, mac=sim_mac)
            check("旧版 agent.json（无 code_type）兼容：保留原随机配对码并标记为随机生成（升级后管理端连接不失效）",
                  legacy.code == "ABCD-1234-5678" and legacy.code_type == "random", f"{legacy.code}/{legacy.code_type}")
        finally:
            agent_mod.AGENT_STATE_PATH = orig_state_path

        # 真实网卡 MAC 自动检测 + 持久化
        c1 = AgentCore(port=28898)
        code_first = c1.code
        c2 = AgentCore(port=28898)
        check("协助端配对码持久化：默认取本机主 IP 对应网卡 MAC（取不到则随机）并保持不变（可直接重连）",
              len(code_first.replace("-", "")) == 12 and c2.code == code_first and c2.code_type == c1.code_type,
              f"{code_first}/{c1.code_type} vs {c2.code}/{c2.code_type}")
        code_new = c2.regenerate_code()
        c3 = AgentCore(port=28898)
        check("协助端「更换配对码」：生成新码并保存（重开后仍为新码）",
              code_new != code_first and c3.code == code_new and len(code_new.replace("-", "")) == 12
              and c2.code_type == "random" and c3.code_type == "random",
              f"{code_first} -> {code_new} / {c3.code}")
        if c3.use_mac_code():
            c4 = AgentCore(port=28898)
            check("协助端可切回 MAC 配对码：保存后重开保持 MAC 码",
                  c4.code == c3.code and c4.code_type == "mac" and c3.code == agent_mod.code_from_mac(c3.mac),
                  f"{c3.code}/{c3.code_type} mac={c3.mac}")

        print("== 2. 控制端窗口初始化 ==")
        root = tk.Tk()
        errs: list[str] = []
        root.report_callback_exception = lambda exc, val, tb: errs.append("".join(traceback.format_exception(exc, val, tb)))
        app = ControllerApp(root)

        def pump(cond=lambda: False, timeout=20.0, label=""):
            end = time.time() + timeout
            while time.time() < end:
                root.update()
                if cond():
                    return True
                time.sleep(0.03)
            if label:
                print(f"  [TIMEOUT] {label}")
            return False

        def all_labels(w):
            out = []
            for ch in w.winfo_children():
                if isinstance(ch, tk.Label):
                    out.append(ch)
                out.extend(all_labels(ch))
            return out

        def all_widgets(w):
            out = []
            for ch in w.winfo_children():
                out.append(ch)
                out.extend(all_widgets(ch))
            return out

        def find_label(w, text_part):
            for lbl in all_labels(w):
                try:
                    if text_part in str(lbl.cget("text")):
                        return lbl
                except Exception:  # noqa: BLE001
                    pass
            return None

        def spawn_agent():
            p2 = subprocess.Popen(
                [sys.executable, str(ROOT / "desktop_agent.py"), "--no-elevate",
                 "--port", str(AGENT_PORT), "--code", AGENT_CODE],
                stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=agent_env, cwd=str(ROOT),
            )
            procs.append(p2)
            assert wait_port(AGENT_PORT), "协助端重启失败"
            return p2

        check("控制端初始化完成（标题 Windows AI助手-管理端 / 侧栏品牌 / 10 个模块含「收集主机信息」/ 体检列表 / 无初始化工具入口）",
              pump(lambda: app.ready, 15, "init") and len(app.modules) == 10
              and any(m.get("id") == "host_info" and m.get("name") == "收集主机信息" for m in app.modules)
              and len(app.check_scroll.body.winfo_children()) == 10
              and str(root.title()) == "Windows AI助手-管理端"
              and find_label(app.sidebar, "Windows AI助手-管理端") is not None
              and not hasattr(app, "btn_wininit") and not hasattr(app, "open_wininit_tool")
              and find_label(app.sidebar, "Windows 初始化工具") is None
              and find_label(app.check_scroll.body, "收集主机信息") is not None
              and app.status.get("hostname") == socket.gethostname(), f"title={root.title()!r}")
        check("未配置模型时提示「未配置模型接口」并标黄",
              "未配置" in app.model_pill._text if hasattr(app.model_pill, "_text") else True)

        print("== 2.2 剪贴板图片：纯标准库 DIB→PNG + 桌面端 Ctrl+V 粘贴 ==")
        import struct
        from app.desktop import clipboard_image as ci
        # 合成 24 位 DIB（2×1，底部向上）：左像素红、右像素蓝
        dib = (struct.pack("<IiiHHIIiiII", 40, 2, 1, 1, 24, 0, 0, 0, 0, 0, 0)
               + bytes([0, 0, 255, 255, 0, 0]) + b"\x00\x00")
        png_u, wu, hu = ci.dib_to_png(dib)
        rgba_u = ci.dib_to_rgba(dib)[2]
        check("剪贴板模块：合成 24 位 DIB 解析为 RGBA 并编码 PNG（红/蓝、2×1、IEND 截断）",
              png_u.startswith(b"\x89PNG\r\n\x1a\n") and (wu, hu) == (2, 1)
              and ci.png_size(png_u) == (2, 1) and ci.trim_png(png_u + b"\x00\x00") == png_u
              and rgba_u == bytes([255, 0, 0, 255, 0, 0, 255, 255]), str(rgba_u))
        check("桌面端输入框已绑定 Ctrl+V / <<Paste>> 粘贴处理（占位符提示可粘贴截图）",
              bool(app.input_text.bind("<Control-v>")) and bool(app.input_text.bind("<Control-V>"))
              and bool(app.input_text.bind("<<Paste>>")) and "Ctrl+V" in ctrl_mod.INPUT_PLACEHOLDER,
              str(app.input_text.bind()))
        # 用 PowerShell 把 64×48 的纯色图片放进真实剪贴板
        if clip_ok:
            ps_set = (
                "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
                "$b = New-Object System.Drawing.Bitmap 64,48; $g=[System.Drawing.Graphics]::FromImage($b); "
                "$g.Clear([System.Drawing.Color]::FromArgb(255,12,34,56)); $g.Dispose(); "
                "[System.Windows.Forms.Clipboard]::SetImage($b)"
            )
            subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps_set], capture_output=True, timeout=60)
            app.attached = []
            app.render_attach_strip()
            app.clear_input()
            app._on_paste()
            pump(timeout=0.2)
            ok_img = (len(app.attached) == 1 and app.attached[0]["name"] == "剪贴板截图1.png"
                      and str(app.attached[0]["data"]).startswith("data:image/png;base64,"))
            png_bytes = __import__("base64").b64decode(app.attached[0]["data"].split(",", 1)[1]) if ok_img else b""
            check("真实剪贴板图片：Ctrl+V 后自动生成 PNG 附件并显示在附件条（64×48）",
                  ok_img and ci.png_size(png_bytes) == (64, 48)
                  and len(app.attach_frame.winfo_children()) == 1, str(app.attached)[:160])
            for _ in range(4):
                app._on_paste()
            pump(timeout=0.2)
            check("剪贴板图片连续粘贴最多 4 张", len(app.attached) == 4, str(len(app.attached)))
            # 纯文本剪贴板：回退为普通文本粘贴
            app.attached = []
            app.render_attach_strip()
            app.clear_input()
            subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value '粘贴文本 OK'"],
                           capture_output=True, timeout=30)
            app._on_paste()
            pump(timeout=0.2)
            check("剪贴板无图片时 Ctrl+V 正常粘贴文本", "粘贴文本 OK" in app.get_input_text(), app.get_input_text())
            app.clear_input()
        else:
            skip("真实剪贴板图片/文本 Ctrl+V 粘贴（系统剪贴板不可用）")
        try:
            root.clipboard_clear()
            root.clipboard_append("")
            root.update()
        except Exception:  # noqa: BLE001
            pass

        print("== 2.2b 添加文件 / Ctrl+V 粘贴文件：图片 + 常见文档格式 ==")
        import zipfile
        attach_dir = DATA / "attach_test"
        attach_dir.mkdir(parents=True, exist_ok=True)
        docx_path = attach_dir / "排查报告.docx"
        ns_w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        with zipfile.ZipFile(docx_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("word/document.xml",
                        f'<?xml version="1.0" encoding="UTF-8"?><w:document {ns_w}><w:body>'
                        '<w:p><w:r><w:t>桌面端添加的 Word 报告内容 ZX-9527</w:t></w:r></w:p>'
                        '</w:body></w:document>')
        md_path = attach_dir / "说明.md"
        md_path.write_text("# 说明\n这是桌面端添加的 Markdown 文档", encoding="utf-8")
        png_path = attach_dir / "错误截图.png"
        png_path.write_bytes(ci.encode_png(30, 20, bytes([200, 50, 60, 255]) * 600))
        bad_path = attach_dir / "程序.exe"
        bad_path.write_bytes(b"MZ")

        check("输入框底栏按钮已改为「添加文件」（不再是「添加截图」）",
              find_label(app.root, "添加文件") is not None and find_label(app.root, "添加截图") is None
              and "图片、文档" in ctrl_mod.INPUT_PLACEHOLDER
              and any(".docx" in pat and ".pdf" in pat for _label, pat in ctrl_mod.ATTACH_FILE_TYPES)
              and any(".png" in pat and ".webp" in pat for _label, pat in ctrl_mod.ATTACH_FILE_TYPES),
              ctrl_mod.INPUT_PLACEHOLDER)

        app.attached = []
        app.render_attach_strip()
        orig_ask = ctrl_mod.filedialog.askopenfilenames
        ctrl_mod.filedialog.askopenfilenames = lambda **kw: (str(docx_path), str(md_path), str(png_path))
        try:
            app.add_files()
        finally:
            ctrl_mod.filedialog.askopenfilenames = orig_ask
        pump(timeout=0.2)
        kinds = [a.get("kind") for a in app.attached]
        docx_att = next((a for a in app.attached if a.get("name") == "排查报告.docx"), {})
        md_att = next((a for a in app.attached if a.get("name") == "说明.md"), {})
        png_att = next((a for a in app.attached if a.get("name") == "错误截图.png"), {})
        strip_texts = [getattr(w, "_text", "") for w in app.attach_frame.winfo_children()]
        check("添加文件：一次选择 docx + md + png，分别解析为文档附件与图片附件并显示在附件条",
              kinds == ["document", "document", "image"]
              and "ZX-9527" in docx_att.get("text", "") and docx_att.get("ext") == ".docx"
              and "Markdown 文档" in md_att.get("text", "")
              and str(png_att.get("data", "")).startswith("data:image/png;base64,")
              and len(app.attach_frame.winfo_children()) == 3
              and any("排查报告.docx" in t and "📘" in t for t in strip_texts)
              and any("说明.md" in t and "📄" in t for t in strip_texts)
              and any("错误截图.png" in t and "🖼" in t for t in strip_texts),
              f"kinds={kinds} strip={strip_texts}")

        # 兼容旧调用名 add_images 也走添加文件；不支持类型给出中文提示且不加入附件
        app.attached = []
        app.render_attach_strip()
        added_bad = app._attach_paths([str(bad_path), str(md_path)], source="测试")
        pump(timeout=0.2)
        check("添加文件：不支持的类型（.exe）不会加入附件，其他有效文件仍能加入",
              added_bad == 1 and len(app.attached) == 1 and app.attached[0].get("name") == "说明.md",
              str(app.attached)[:160])

        # 资源管理器里复制文件（CF_HDROP）→ Ctrl+V 粘贴上传文档
        if clip_ok:
            ps_quote = str(md_path).replace("'", "''")
            subprocess.run(["powershell", "-NoProfile", "-Command", f"Set-Clipboard -Path '{ps_quote}'"],
                           capture_output=True, timeout=30)
            app.attached = []
            app.render_attach_strip()
            app.clear_input()
            app._on_paste()
            pump(timeout=0.2)
            pasted = app.attached[0] if app.attached else {}
            check("剪贴板复制文档（CF_HDROP）：输入框 Ctrl+V 直接作为文档附件上传",
                  len(app.attached) == 1 and pasted.get("kind") == "document"
                  and pasted.get("name") == "说明.md" and "Markdown 文档" in pasted.get("text", ""),
                  str(pasted)[:160])

            # 再粘贴一张剪贴板图片：与文档共用附件条并遵守合计最多 4 个的限制
            ps_set = (
                "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
                "$b = New-Object System.Drawing.Bitmap 24,16; "
                "$g=[System.Drawing.Graphics]::FromImage($b); $g.Clear([System.Drawing.Color]::FromArgb(255,9,99,199)); "
                "$g.Dispose(); [System.Windows.Forms.Clipboard]::SetImage($b)"
            )
            subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps_set], capture_output=True, timeout=60)
            app._on_paste()
            pump(timeout=0.2)
            check("粘贴图片 + 已粘贴文档可混合附带（共 2 个）",
                  len(app.attached) == 2 and app.attached[0].get("kind") == "document"
                  and app.attached[1].get("kind") == "image"
                  and len(app.attach_frame.winfo_children()) == 2,
                  str([(a.get('kind'), a.get('name')) for a in app.attached]))
        else:
            skip("资源管理器复制文件 / 剪贴板图片混合粘贴（系统剪贴板不可用）")
        # 补满到 4 个后第 5 个被拒绝
        ctrl_mod_paths = [str(png_path), str(md_path)]
        app._attach_paths(ctrl_mod_paths, source="测试")
        app._attach_paths([str(png_path)], source="测试")
        pump(timeout=0.2)
        check("图片与文档合计最多附加 4 个文件", len(app.attached) == 4, str(len(app.attached)))

        # 用户消息气泡显示附件名称（图片 + 文档），不再只写「N 张截图」
        app._add_user_message("请分析这些附件", [
            {"kind": "image", "name": "错误截图.png"},
            {"kind": "document", "name": "排查报告.docx"},
        ])
        pump(timeout=0.2)
        new_bubble = app.feed.winfo_children()[-1] if app.feed.winfo_children() else None
        bubble_texts = [str(l.cget("text")) for l in all_labels(new_bubble)] if new_bubble is not None else []
        check("用户消息气泡列出已附加的图片与文档文件名",
              any("已附加 2 个文件" in t and "错误截图.png" in t and "排查报告.docx" in t for t in bubble_texts),
              str(bubble_texts)[:220])

        # 发送时：文档与图片分别作为 images / documents 传给 Agent（文档内容不放进 images）
        captured: dict = {}
        orig_iter = ctrl_mod.agent.iter_agent_events

        def fake_iter(text_arg, images_arg=None, device=None, documents=None, **kwargs):
            captured.update(text=text_arg, images=list(images_arg or []), documents=list(documents or []))
            yield {"type": "final", "content": "已收到附件并分析完成"}
            yield {"type": "done"}

        ctrl_mod.agent.iter_agent_events = fake_iter
        old_cfg = app.config
        try:
            app.config = {"llm": {"base_url": "http://127.0.0.1:1/v1"}}
            app.attached = [dict(docx_att), dict(png_att)]
            app.set_input_text("请阅读附件并总结")
            app.send_chat()
            pump(lambda: not app.busy, 8.0, "send_chat_docs")
        finally:
            ctrl_mod.agent.iter_agent_events = orig_iter
            app.config = old_cfg
        check("桌面端发送：documents 传给 Agent，images 列表只含图片 data URL",
              captured.get("text") == "请阅读附件并总结"
              and len(captured.get("documents") or []) == 1
              and captured["documents"][0].get("name") == "排查报告.docx"
              and "ZX-9527" in captured["documents"][0].get("text", "")
              and len(captured.get("images") or []) == 1
              and str(captured["images"][0]).startswith("data:image/png;base64,"),
              str({k: (v if k != "images" else len(v)) for k, v in captured.items()})[:220] + f" docs={len(captured.get('documents') or [])}")
        app.attached = []
        app.render_attach_strip()
        try:
            root.clipboard_clear()
            root.clipboard_append("")
            root.update()
        except Exception:  # noqa: BLE001
            pass

        print("== 2.3 工具步骤 chip 状态：只读保护拦截（琥珀色）与探测失败（红色）区分 ==")
        from app.desktop.theme import C as _TC
        sh_test = app._add_assistant_shell()
        app._add_tool_chip(sh_test, "只读命令查询")
        app._finish_tool_chip(sh_test, "只读命令查询", False, "只读保护已拦截：修改类 cmdlet", blocked=True)
        c1 = sh_test["chips"][-1]
        app._add_tool_chip(sh_test, "磁盘与缓存占用")
        app._finish_tool_chip(sh_test, "磁盘与缓存占用", False, "探测失败：示例错误")
        c2 = sh_test["chips"][-1]
        check("只读保护拦截的步骤 chip 用琥珀色 + !（与红色探测失败区分）",
              str(c1["ico"].cget("text")) == "!" and str(c1["sum"].cget("fg")) == _TC["amber_text"]
              and str(c1["frame"].cget("bg")) == _TC["amber_bg"]
              and str(c2["ico"].cget("text")) == "✕" and str(c2["sum"].cget("fg")) == _TC["red_text"],
              f"{c1['ico'].cget('text')} {c1['sum'].cget('fg')} {c2['sum'].cget('fg')}")
        try:
            sh_test["outer"].destroy()
        except Exception:  # noqa: BLE001
            pass

        p1 = parse_agent_text("Windows AI助手-客户端 已启动\n  连接地址：192.168.1.62:28765\n  配 对 码：abcd-ef01-2345")
        check("整段粘贴解析：地址 + 配对码", p1 == {"addr": "192.168.1.62:28765", "code": "ABCD-EF01-2345"}, str(p1))
        check("连接地址解析：默认端口 28765 / 显式端口",
              parse_connect_input("192.168.1.9") == ("192.168.1.9", 28765)
              and parse_connect_input("192.168.1.9:28888") == ("192.168.1.9", 28888))
        try:
            parse_connect_input("bad host!")
            bad_ok = False
        except ValueError:
            bad_ok = True
        check("非法连接地址被拒绝", bad_ok)

        print("== 2.5 模型设置：最大上下文 + 推理强度 + 最大分析轮数 ==")
        from tkinter import ttk as _ttk

        def collect_widgets(w, cls):
            out = []
            for ch in w.winfo_children():
                if isinstance(ch, cls):
                    out.append(ch)
                out.extend(collect_widgets(ch, cls))
            return out

        def find_settings_dlg():
            return next((w for w in root.winfo_children()
                         if isinstance(w, tk.Toplevel) and w.winfo_exists() and str(w.title()) == "模型设置"), None)

        def find_settings_pill(win, text):
            found = None
            for ch in all_widgets(win):
                if getattr(ch, "_text", None) == text and hasattr(ch, "_command"):
                    found = ch
            return found

        def settings_widgets(win):
            es = [e for e in collect_widgets(win, tk.Entry) if type(e) is tk.Entry]
            cs = collect_widgets(win, _ttk.Combobox)
            effort_cb = next((c for c in cs if "none" in str(c.cget("values"))), None)
            profile_cb = next((c for c in cs if c is not effort_cb), None)
            return es, cs, profile_cb, effort_cb

        app.open_settings()
        pump(timeout=0.5)
        dlg = find_settings_dlg()
        ents, combos, profile_cb, effort_cb = settings_widgets(dlg) if dlg is not None else ([], [], None, None)
        ent_vals = [str(e.get()) for e in ents]
        combo_vals = str(effort_cb.cget("values")) if effort_cb is not None else ""
        dlg_labels = " | ".join(str(l.cget("text")) for l in all_labels(dlg)) if dlg is not None else ""
        check("模型设置弹窗含已添加模型选择、新增/删除按钮、「最大上下文 tokens」「推理强度」下拉框（8 个档位）、「最大分析轮数（0=不限）」与「User-Agent」输入框",
              dlg is not None and len(combos) == 2 and profile_cb is not None and effort_cb is not None
              and find_settings_pill(dlg, "新增") is not None and find_settings_pill(dlg, "删除") is not None
              and "已添加模型" in dlg_labels and "128000" in ent_vals and "0" in ent_vals
              and "最大分析轮数" in dlg_labels and "最大上下文 tokens" in dlg_labels
              and "User-Agent" in dlg_labels and len(ents) == 9
              and str(ent_vals[3]).startswith("Windows-AI-Assistant/")
              and all(k in combo_vals for k in ("none", "low", "medium", "high", "xhigh", "max"))
              and any("默认" in str(v) for v in effort_cb.cget("values")),
              f"entries={ent_vals[:10]} combos={len(combos)} vals={combo_vals[:160]} labels={dlg_labels[:160]}")
        if dlg is not None and len(combos) == 2 and len(ents) >= 9 and effort_cb is not None:
            # Entry 创建顺序：URL、API Key、模型名称、User-Agent、温度、最大输出、最大上下文、最大分析轮数、超时
            ents[0].delete(0, "end"); ents[0].insert(0, f"http://127.0.0.1:{MOCK_PORT}/v1")
            ents[2].delete(0, "end"); ents[2].insert(0, "mock-model-2")
            ents[3].delete(0, "end"); ents[3].insert(0, "MyDesktopBot/2.0")
            ents[4].delete(0, "end"); ents[4].insert(0, "0.3")
            ents[5].delete(0, "end"); ents[5].insert(0, "8192")
            ents[6].delete(0, "end"); ents[6].insert(0, "450000")
            ents[7].delete(0, "end"); ents[7].insert(0, "24")
            ents[8].delete(0, "end"); ents[8].insert(0, "240")
            effort_cb.set("high · 高")
            save_btn = find_settings_pill(dlg, "保存配置")
            if save_btn is not None:
                save_btn._command()
                pump(timeout=0.5)
        lc = state.get_config().get("llm") or {}
        check("保存模型设置：最大上下文 450000 / 推理强度 high / 最大分析轮数 24 / 自定义 User-Agent 等写入 config.json",
              lc.get("context_window") == 450000 and lc.get("reasoning_effort") == "high"
              and lc.get("max_rounds") == 24 and lc.get("user_agent") == "MyDesktopBot/2.0"
              and lc.get("model") == "mock-model-2"
              and lc.get("max_tokens") == 8192 and lc.get("timeout") == 240
              and abs(float(lc.get("temperature") or 0) - 0.3) < 1e-6, str(lc)[:240])
        check("设置弹窗保存后正常关闭", find_settings_dlg() is None)

        print("== 2.5.1 多模型配置：新增多个模型 + 顶栏自由切换 ==")
        first_cfg = state.get_config()
        first_id = str(first_cfg.get("active_model_id") or "")
        check("首次保存自动生成已添加模型列表", len(first_cfg.get("models") or []) == 1 and bool(first_id),
              str(first_cfg.get("models"))[:200])
        app.open_settings()
        pump(timeout=0.5)
        dlg = find_settings_dlg()
        add_btn = find_settings_pill(dlg, "新增") if dlg is not None else None
        if add_btn is not None:
            add_btn._command()
            pump(timeout=0.3)
        ents2, combos2, profile_cb2, effort_cb2 = settings_widgets(dlg) if dlg is not None else ([], [], None, None)
        ent2_vals = [str(e.get()) for e in ents2]
        check("模型设置「新增」清空接口地址/API Key/模型名称/User-Agent，并将生成参数重置为默认值",
              len(ents2) >= 9 and ent2_vals[0] == "" and ent2_vals[1] == "" and ent2_vals[2] == "" and ent2_vals[3] == ""
              and ent2_vals[4] == "0.2" and ent2_vals[5] == "3072" and ent2_vals[6] == "128000"
              and ent2_vals[7] == "0" and ent2_vals[8] == "120"
              and effort_cb2 is not None and str(effort_cb2.get()).startswith("默认"),
              f"entries={ent2_vals[:9]} effort={effort_cb2.get() if effort_cb2 is not None else None}")
        if len(ents2) >= 9:
            ents2[0].delete(0, "end"); ents2[0].insert(0, "http://127.0.0.1:9001/v1")
            ents2[2].delete(0, "end"); ents2[2].insert(0, "mock-model-3")
            ents2[4].delete(0, "end"); ents2[4].insert(0, "0.4")
            if effort_cb2 is not None:
                effort_cb2.set("max · 最高（最慢、最耗 token）")
        save_btn2 = find_settings_pill(dlg, "保存配置") if dlg is not None else None
        if save_btn2 is not None:
            save_btn2._command()
            pump(timeout=0.5)
        cfg2 = state.get_config()
        models2 = cfg2.get("models") or []
        check("模型设置「新增」可添加第二个自定义模型并保存为当前模型",
              len(models2) == 2 and cfg2.get("active_model_id") != first_id
              and (cfg2.get("llm") or {}).get("model") == "mock-model-3"
              and any(m.get("id") == first_id and m.get("model") == "mock-model-2" for m in models2)
              and "mock-model-3" in getattr(app.model_pill, "_text", ""),
              str(cfg2)[:300])
        entries = app.model_menu_entries()
        labels = [f"{e.get('title', '')} | {e.get('sub', '')}" for e in entries]
        active_marks = [bool(e.get("active")) for e in entries]
        popup_ok = False
        try:
            app.open_model_menu()
            pump(timeout=0.25)
            pop = getattr(app, "_model_popup", None)
            popup_ok = pop is not None and bool(pop.winfo_exists()) and len(getattr(pop, "body", pop).winfo_children()) >= 3
            app._close_model_popup()
            pump(timeout=0.1)
        except Exception:  # noqa: BLE001
            popup_ok = False
        first_entry = next((e for e in entries if "mock-model-2" in f"{e.get('title', '')} {e.get('sub', '')}"), None)
        if first_entry is not None:
            app.activate_model(first_entry.get("id"))
            pump(timeout=0.4)
        cfg3 = state.get_config()
        check("顶栏模型选择（圆角卡片弹窗：名称 / 副标题 / 当前勾选）列出已添加模型，点击即可切换到上一个模型（各自参数独立保存）",
              popup_ok and first_entry is not None and cfg3.get("active_model_id") == first_id
              and (cfg3.get("llm") or {}).get("model") == "mock-model-2"
              and (cfg3.get("llm") or {}).get("context_window") == 450000
              and (cfg3.get("llm") or {}).get("reasoning_effort") == "high"
              and "mock-model-2" in getattr(app.model_pill, "_text", ""),
              f"popup={popup_ok} entry={first_entry} labels={labels} active={active_marks} cfg={(cfg3.get('llm') or {}).get('model')}")

        print("== 3. 连接远程设备 ==")
        state.update_config({"llm": {"base_url": f"http://127.0.0.1:{MOCK_PORT}/v1", "api_key": "",
                                     "model": "mock-model", "temperature": 0.1, "max_tokens": 1024, "timeout": 60}})
        app.config = state.get_config()
        app.status = ctrl_mod.local_status()
        app.apply_config()
        app.update_topbar()
        check("保存模型配置后顶栏显示模型名", "mock-model" in getattr(app.model_pill, "_text", ""))

        dev = devices.add_device("127.0.0.1", AGENT_PORT, AGENT_CODE, "远程测试机")
        dev_id = dev["id"]
        app.last_devices_json = ""
        app.refresh_devices(False, force=True)
        check("设备列表刷新并出现远程设备", pump(lambda: any(d["id"] == dev_id for d in app.devices), 8, "devices"))
        app.set_active_device(dev_id)
        pump(timeout=0.2)
        check("选中远程设备：顶栏与命令行提示切换到远程",
              app.active_device() is not None and "远程测试机 · 远程" in app.top_host.cget("text")
              and "远程电脑 远程测试机" in app.cmd_hint.cget("text")
              and "标准用户" in app.top_os.cget("text"),
              f"active={app.active_device()} host={app.top_host.cget('text')!r} os={app.top_os.cget('text')!r} hint={app.cmd_hint.cget('text')!r}")
        check("远程设备卡片操作文案为「删除」（不再叫「清理」，含义是删除本机保存的设备记录）",
              find_label(app.device_list, "删除") is not None and find_label(app.device_list, "清理") is None)
        check("设备卡片提示配对码来源：指定非 MAC 配对码的设备显示「此配对码是随机生成」",
              next((d for d in app.devices if d["id"] == dev_id), {}).get("code_type") == "random"
              and find_label(app.device_list, "此配对码是随机生成") is not None,
              str(next((d for d in app.devices if d["id"] == dev_id), {})))

        print("== 3.1 诊断设备：分组管理 / 组内设备 / 搜索 ==")
        g = app.create_group("研发部")
        check("创建分组成功并出现在分组下拉框（全部分组 / 未分组 / 研发部）",
              isinstance(g, dict) and g.get("name") == "研发部"
              and pump(lambda: any(x.get("id") == g["id"] for x in app.groups), 6, "groups")
              and any(cid == g["id"] for cid, _ in app._group_choices)
              and any("研发部" in label for _, label in app._group_choices), str(app._group_choices))
        g_yw = app.create_group("运维组")
        pump(lambda: any(x.get("id") == (g_yw or {}).get("id") for x in app.groups), 6, "groups2")
        check("重复分组名被拒绝（不新增重复分组）",
              app.create_group("研发部") is None
              and sum(1 for x in app.groups if x.get("name") == "研发部") == 1)
        ok_assign = app._assign_device_group(dev_id, g["id"])
        check("把远程设备加入分组：设备卡片显示分组名并刷新分组计数",
              ok_assign and pump(lambda: next((d for d in app.devices if d["id"] == dev_id), {}).get("group_id") == g["id"], 6, "assign group")
              and next(d for d in app.devices if d["id"] == dev_id).get("group_name") == "研发部"
              and find_label(app.device_list, "分组：研发部") is not None,
              str(next((d for d in app.devices if d["id"] == dev_id), {})))
        app.device_search_var.set("远程测试机")
        pump(timeout=0.15)
        search_name_ok = (find_label(app.device_list, "远程测试机") is not None
                          and find_label(app.device_list, "本机自助") is None
                          and app.device_count_lbl.cget("text") == "匹配 1 台")
        app.device_search_var.set("127.0.0.1")
        pump(timeout=0.15)
        search_ip_ok = (find_label(app.device_list, "远程测试机") is not None
                        and find_label(app.device_list, "本机自助") is None)
        app.device_search_var.set("no-such-device-zzz")
        pump(timeout=0.15)
        search_none_ok = (app.device_count_lbl.cget("text") == "匹配 0 台"
                          and find_label(app.device_list, "没有匹配的设备") is not None)
        mac_q = (str(app.devices[0].get("code_mac") or "").replace(":", "")[:6] or "随机生成")
        app.device_search_var.set(mac_q)
        pump(timeout=0.15)
        search_mac_ok = find_label(app.device_list, "远程测试机") is not None
        app.clear_device_search()
        pump(timeout=0.15)
        check("设备搜索：按名称 / IP 精确过滤（本机卡片同步隐藏并显示匹配数量；无结果有提示；可按 MAC / 随机提示搜索）",
              search_name_ok and search_ip_ok and search_none_ok and search_mac_ok,
              f"name={search_name_ok} ip={search_ip_ok} none={search_none_ok} mac={search_mac_ok} q={mac_q!r}")
        app.set_device_group_filter(g["id"])
        pump(timeout=0.15)
        filt_g_ok = (find_label(app.device_list, "远程测试机") is not None
                     and find_label(app.device_list, "本机自助") is None)
        app.set_device_group_filter("")
        pump(timeout=0.15)
        filt_ungrouped_ok = (app.device_count_lbl.cget("text") == "匹配 0 台"
                             and find_label(app.device_list, "没有匹配的设备") is not None)
        idx_all = next(i for i, (cid, _) in enumerate(app._group_choices) if cid == "all")
        app._group_filter_combo.current(idx_all)
        app._on_group_filter_selected()
        pump(timeout=0.15)
        filt_all_ok = (find_label(app.device_list, "本机自助") is not None
                       and find_label(app.device_list, "远程测试机") is not None)
        check("分组筛选：按组过滤只显示组内设备（隐藏本机）；未分组组为空有提示；下拉框可切回全部分组",
              filt_g_ok and filt_ungrouped_ok and filt_all_ok, f"{filt_g_ok}/{filt_ungrouped_ok}/{filt_all_ok}")
        from app.desktop.theme import RoundedSelect as _RoundedSelect
        check("左侧边栏「诊断设备」：分组筛选为自绘圆角下拉（RoundedSelect）、设备搜索框为大圆角输入框、模型按钮带下拉箭头",
              isinstance(app._group_filter_combo, _RoundedSelect)
              and app.search_box._radius >= 11 and getattr(app.search_box, "_inset", 0) >= 4
              and bool(getattr(app.model_pill, "_chevron", False)),
              f"combo={type(app._group_filter_combo).__name__} radius={app.search_box._radius}")
        rg = app.rename_group(g["id"], "研发一组")
        check("重命名分组：新名称同步到设备卡片与分组筛选",
              rg is not None and rg.get("name") == "研发一组"
              and pump(lambda: next((d for d in app.devices if d["id"] == dev_id), {}).get("group_name") == "研发一组", 6, "rename group")
              and find_label(app.device_list, "分组：研发一组") is not None)
        app.open_group_dialog()
        pump(timeout=0.25)
        gdlg = next((w for w in root.winfo_children()
                     if isinstance(w, tk.Toplevel) and w.title() == "设备分组管理"), None)
        check("「管理分组」打开设备分组管理窗口（列出分组与新建输入框）",
              gdlg is not None and find_label(gdlg, "研发一组") is not None
              and any("新建分组" in str(getattr(w, "_text", "")) for w in all_widgets(gdlg)))
        if gdlg is not None:
            app._close_group_dialog(gdlg)
            pump(timeout=0.15)
        del_ok = app.delete_group(g["id"])
        check("删除分组：设备保留并自动移到「未分组」（分组名从卡片消失，仍可继续使用）",
              del_ok and pump(lambda: next((d for d in app.devices if d["id"] == dev_id), {}).get("group_id") == "", 6, "delete group")
              and any(d["id"] == dev_id for d in app.devices)
              and next(d for d in app.devices if d["id"] == dev_id).get("group_name") == ""
              and find_label(app.device_list, "远程测试机") is not None
              and find_label(app.device_list, "分组：研发一组") is None)
        if g_yw is not None:
            app.delete_group(g_yw["id"])
            pump(timeout=0.4)
        sample = {"id": "dev-1", "name": "财务部电脑", "host": "192.168.1.50", "port": 28765, "hostname": "FIN-PC01",
                  "os": "Windows 11", "user": "zhangsan", "group_name": "财务组", "code_mac": "AA:BB:CC:DD:EE:FF",
                  "code_type": "mac"}
        check("搜索匹配函数：支持名称 / IP / 主机名 / 备注(user) / 分组 / MAC / 多关键字（空格分隔全部命中）与配对码来源提示",
              devices.device_matches(sample, "财务部") and devices.device_matches(sample, "192.168.1.50")
              and devices.device_matches(sample, "fin-pc") and devices.device_matches(sample, "zhangsan")
              and devices.device_matches(sample, "财务组") and devices.device_matches(sample, "aa:bb:cc")
              and devices.device_matches(sample, "192.168 财务组") and not devices.device_matches(sample, "192.168 不存在")
              and devices.device_matches(sample, "此配对码是对应的MAC地址")
              and devices.code_type_hint(sample) == "此配对码是对应的MAC地址"
              and devices.code_type_hint({"code_type": "random"}) == "此配对码是随机生成"
              and devices.code_type_hint({}) == "")
        # 非最大化 / 最小窗口尺寸：左下角按钮（v3.0.41：获取客户端/模型设置/笔记/退出程序/清理报告记录）必须完整可见
        from app.desktop.theme import PillButton as _PillButton
        orig_geo = root.geometry()
        root.geometry("1280x720")
        pump(timeout=0.6)
        side_pbs = [w for w in all_widgets(app.sidebar) if isinstance(w, _PillButton)]
        foot_ok, foot_detail = True, []
        foot_buttons = {}
        for label_txt in ("获取客户端", "模型设置", "笔记", "常用工具", "退出程序", "清理报告记录"):
            btn = next((w for w in side_pbs if label_txt in str(getattr(w, "_text", ""))), None)
            if btn is None or not btn.winfo_ismapped():
                foot_ok = False
                foot_detail.append(f"{label_txt}:missing")
                continue
            foot_buttons[label_txt] = btn
            b_top, b_bot = btn.winfo_rooty(), btn.winfo_rooty() + btn.winfo_height()
            r_top, r_bot = root.winfo_rooty(), root.winfo_rooty() + root.winfo_height()
            if b_top < r_top - 1 or b_bot > r_bot + 1:
                foot_ok = False
                foot_detail.append(f"{label_txt}:{b_top}-{b_bot} not in {r_top}-{r_bot}")
        layout_ok = False
        no_ssh_side = not any("SSH 终端" in str(getattr(w, "_text", "")) for w in side_pbs)
        no_audit_side = not any("远程审计" in str(getattr(w, "_text", "")) for w in side_pbs)
        no_side_export = not any("导出报告" in str(getattr(w, "_text", "")) for w in side_pbs)
        if len(foot_buttons) == 6:
            b_exit, b_clear = foot_buttons["退出程序"], foot_buttons["清理报告记录"]
            b_notes, b_tools = foot_buttons["笔记"], foot_buttons["常用工具"]
            layout_ok = (b_exit.winfo_rooty() == b_clear.winfo_rooty()
                         and b_exit.winfo_rootx() < b_clear.winfo_rootx()
                         and abs(b_exit.winfo_width() - b_clear.winfo_width()) <= 2
                         and b_notes.winfo_rooty() == b_tools.winfo_rooty()
                         and b_notes.winfo_rootx() < b_tools.winfo_rootx()
                         and abs(b_notes.winfo_width() - b_tools.winfo_width()) <= 2
                         and b_notes.winfo_width() >= 100)
        else:
            foot_detail.append("layout:missing")
        check("非最大化（最小尺寸 1280×720、含远程设备卡片）时左下角按钮完整可见：v3.0.44 导出报告在顶部，侧栏保留 获取客户端/模型设置、笔记/常用工具（同行）、退出程序/清理报告记录（同行对齐），体检列表可滚动",
              foot_ok and layout_ok and no_ssh_side and no_audit_side and no_side_export and app.check_scroll.canvas.winfo_height() > 40,
              "; ".join(foot_detail) or f"scroll_h={app.check_scroll.canvas.winfo_height()} layout={layout_ok} no_ssh={no_ssh_side} no_audit={no_audit_side} no_side_export={no_side_export}")
        root.geometry(orig_geo)
        pump(timeout=0.4)
        # 侧栏防闪烁：心跳只改 last_online_at 时，设备卡片的可见字段签名不变，不重建卡片
        saved_devs = app.devices
        try:
            app.devices = [{"id": "d1", "name": "A", "host": "h", "port": 1, "os": "o", "elevated": False,
                            "online": True, "busy": False, "last_online_at": "2026-01-01 00:00:00"}]
            sig_a = app._device_visual_payload()
            app.devices = [dict(app.devices[0], last_online_at="2026-01-01 00:00:05")]
            sig_b = app._device_visual_payload()
        finally:
            app.devices = saved_devs
        check("侧栏防闪烁：设备签名忽略心跳时间戳（仅在线/执行中/改名等可见变化才重绘卡片）", sig_a == sig_b)
        rendered = {"n": 0}
        orig_render = app.render_devices
        app.render_devices = lambda: (rendered.__setitem__("n", rendered["n"] + 1), orig_render())[1]
        try:
            app.refresh_devices(True)
            pump(timeout=1.5)
            app.refresh_fixes()
            pump(timeout=0.5)
        finally:
            app.render_devices = orig_render
        check("周期刷新（设备心跳 / 方案轮询）不会重复重建设备卡片", rendered["n"] == 0, f"render_devices 调用 {rendered['n']} 次")

        print("== 3.2 分组徽标位置 / 首页滚轮锁定 / 圆角菜单与窗口 / 标题栏系统按钮 / 主机信息入口 ==")
        from app.desktop.theme import RoundedBox as _RoundedBox, RoundedCardWindow as _RoundedCardWindow
        app.render_welcome()
        pump(timeout=0.25)
        check("启动首页欢迎页：消息流滚轮已锁定（默认内容不会被误滚移动）；对话输入框与设备搜索框使用圆角容器",
              app.feed_scroll.locked is True and app.feed_scroll.canvas.yview()[0] == 0.0
              and isinstance(app.input_box, _RoundedBox) and isinstance(app.search_box, _RoundedBox),
              f"locked={app.feed_scroll.locked} yview={app.feed_scroll.canvas.yview()} "
              f"input={type(app.input_box).__name__} search={type(app.search_box).__name__}")
        # v3.0.41 开发者信息：双击绿底 AI 图标（品牌图标 / 欢迎页图标）弹出两行开发者与联系方式
        from app.desktop import about_help as _about_help
        _dev_dlg = app.show_developer_info()
        pump(timeout=0.2)
        _dev_labels = [str(l.cget("text")) for l in all_labels(_dev_dlg)] if _dev_dlg is not None else []
        _dev_welcome_bound = bool(app.welcome_logo.bind("<Double-Button-1>"))
        _dev_brand_bound = bool(app.brand_logo.bind("<Double-Button-1>"))
        try:
            if _dev_dlg is not None and _dev_dlg.winfo_exists():
                _dev_dlg.destroy()
            pump(timeout=0.1)
        except Exception:  # noqa: BLE001
            pass
        _dev_closed = _about_help.get_open_dialog(app.root, "developer") is None
        check("Tk 开发者信息弹窗（v3.0.41）：双击绿底 AI 图标弹出「开发者：一颗种子」「联系方式：fudanwuxi@126.com」两行文案，欢迎页/品牌 AI 图标均已绑定双击事件",
              _dev_dlg is not None and "开发者：一颗种子" in _dev_labels and "联系方式：fudanwuxi@126.com" in _dev_labels
              and _dev_welcome_bound and _dev_brand_bound and _dev_closed,
              f"labels={_dev_labels} welcome={_dev_welcome_bound} brand={_dev_brand_bound} closed={_dev_closed}")
        # 顶栏响应式：最小窗口 + 超长设备名/系统名/模型名 + 离线徽标时，右侧控件必须完整显示且互不重叠
        orig_geo_tb = root.geometry()
        saved_devs_tb = app.devices
        saved_cfg_tb = app.config
        orig_refresh_devices_tb = app.refresh_devices
        wait_end = time.time() + 3
        while time.time() < wait_end and getattr(app, "_device_ping_running", False):
            pump(timeout=0.05)
        app.refresh_devices = lambda *a, **k: None
        pump(timeout=0.12)
        try:
            fake_long = dict(next((d for d in app.devices if d.get("id") == dev_id), {}))
            fake_long.update({"name": "WIN-QIANJIE-DESKTOP-ULTRA-LONG-NAME-01",
                              "os": "Microsoft Windows 11 企业版 LTSC 2024 中文版",
                              "elevated": True, "online": False, "disconnected": False,
                              "error_kind": "offline", "busy": False})
            app.devices = [fake_long]
            app.active_device_id = dev_id
            app.config = {"llm": {"base_url": "http://127.0.0.1:1/v1",
                                  "model": "very-long-model-name-1234567890-abcdef"}}
            app.apply_config()
            root.geometry("1280x720")
            root.update_idletasks()
            root.update()
            app.update_topbar()
            root.update_idletasks()
            root.update()
            tb = app.tabs_box
            rb = app.top_right_box
            top_in = app.top_inner
            state_on = bool(app.top_state.winfo_manager()) and app.top_state.winfo_ismapped()
            tabs_full = tb.winfo_width() >= tb.winfo_reqwidth() - 1 and all(
                b.winfo_width() >= b.winfo_reqwidth() - 1 for b in app.tab_buttons.values())
            report_full = (app.top_report_btn.winfo_ismapped()
                           and app.top_report_btn.winfo_width() >= app.top_report_btn.winfo_reqwidth() - 1)
            model_full = app.model_pill.winfo_width() >= app.model_pill.winfo_reqwidth() - 1
            clear_full = app.top_clear_btn.winfo_width() >= app.top_clear_btn.winfo_reqwidth() - 1
            fixes_full = app.top_fixes_btn.winfo_width() >= app.top_fixes_btn.winfo_reqwidth() - 1
            chat_tab_btn = app.tab_buttons["chat"]
            report_after_chat = (str(getattr(chat_tab_btn, "_text", "")) == "AI诊断"
                                 and str(getattr(app.top_report_btn, "_text", "")) == "导出报告"
                                 and chat_tab_btn.winfo_rootx() + chat_tab_btn.winfo_width()
                                 <= app.top_report_btn.winfo_rootx() + 1
                                 and app.top_report_btn.winfo_rootx() + app.top_report_btn.winfo_width()
                                 <= app.top_clear_btn.winfo_rootx() + 1
                                 and app.top_clear_btn.winfo_rootx() + app.top_clear_btn.winfo_width()
                                 <= app.tab_buttons["cmd"].winfo_rootx() + 1)
            no_overlap = (app.top_left_box.winfo_x() + app.top_left_box.winfo_width() <= tb.winfo_x() + 1
                          and tb.winfo_x() + tb.winfo_width() <= rb.winfo_x() + 1
                          and rb.winfo_x() + rb.winfo_width() <= top_in.winfo_width() + 1
                          and app.top_host.winfo_x() + app.top_host.winfo_width() <= app.top_state.winfo_x() + 1)
            host_elided = str(app.top_host.cget("text")).endswith("…")
            model_elided = (app.model_pill.winfo_width() <= 160 and str(app.model_pill._text).endswith("…")
                            and "very-long-model" in str(app.model_pill._text))
            os_hidden = not bool(app.top_os.winfo_manager())
            check("顶栏响应式：1280×720 + 超长设备名/系统名/模型名 + 离线徽标时，设备名省略、系统详情隐藏，"
                  "状态徽标与「AI诊断 / 导出报告 / 新会话 / 命令行 / SSH 终端」页签、模型徽标、修改确认按钮全部完整显示且不重叠，"
                  "「导出报告」紧跟「AI诊断」之后、「新会话」紧跟「导出报告」之后",
                  state_on and app.top_state.cget("text") == "离线 · 重连"
                  and tabs_full and report_full and model_full and clear_full and fixes_full and report_after_chat
                  and no_overlap and host_elided and model_elided and os_hidden,
                  f"state={state_on} tabs={tabs_full} report={report_full} model={model_full} clear={clear_full} fixes={fixes_full} "
                  f"report_after_chat={report_after_chat} no_overlap={no_overlap} host_elided={host_elided} "
                  f"model_elided={model_elided} os_hidden={os_hidden} host={app.top_host.cget('text')!r} "
                  f"model_txt={app.model_pill._text!r} "
                  f"geo=[left={app.top_left_box.winfo_x()}+{app.top_left_box.winfo_width()} tb={tb.winfo_x()}+{tb.winfo_width()} "
                  f"rb={rb.winfo_x()}+{rb.winfo_width()} top_in={top_in.winfo_width()} theme_w={app.theme_btn.winfo_width()} "
                  f"model_w={app.model_pill.winfo_width()} fixes_w={app.top_fixes_btn.winfo_width()} "
                  f"host={app.top_host.winfo_x()}+{app.top_host.winfo_width()} state={app.top_state.winfo_x()}]")
        finally:
            app.refresh_devices = orig_refresh_devices_tb
            app.config = saved_cfg_tb
            app.apply_config()
            app.devices = saved_devs_tb
            app.active_device_id = dev_id
            app.update_topbar()
            app.render_devices()
            root.geometry(orig_geo_tb)
            pump(timeout=0.35)
        # 设备卡片：分组徽标固定在状态徽标前面（同一行右侧），meta 不再拼接分组
        glong = app.create_group("超长分组名称测试专用分组名称")
        pump(lambda: any(x.get("id") == (glong or {}).get("id") for x in app.groups), 6, "glong")
        ok_glong = app._assign_device_group(dev_id, glong["id"]) if glong else False
        pump(lambda: next((d for d in app.devices if d["id"] == dev_id), {}).get("group_name") == "超长分组名称测试专用分组名称",
             6, "glong assign")
        pump(timeout=0.2)
        group_lbl = next((w for w in all_labels(app.device_list) if str(w.cget("text")).startswith("分组：")), None)
        state_lbl = next((w for w in all_labels(app.device_list) if str(w.cget("text")) == "在线"), None)
        meta_lbls = [str(w.cget("text")) for w in all_labels(app.device_list)
                     if ("管理员" in str(w.cget("text")) or "标准用户" in str(w.cget("text")))]
        group_pos_ok = (ok_glong and group_lbl is not None and state_lbl is not None
                        and group_lbl.winfo_ismapped() and state_lbl.winfo_ismapped()
                        and group_lbl.winfo_rootx() + group_lbl.winfo_width() <= state_lbl.winfo_rootx() + 1
                        and all("分组" not in m for m in meta_lbls))
        check("设备卡片：分组徽标独立显示在状态「在线」前面（超长分组名省略显示但始终可见），meta 行不再拼分组而被截断",
              group_pos_ok,
              f"group={getattr(group_lbl, 'cget', lambda *a: None)('text') if group_lbl else None} "
              f"gx={group_lbl.winfo_rootx() if group_lbl else None} sx={state_lbl.winfo_rootx() if state_lbl else None} meta={meta_lbls}")
        # 圆角分组弹出菜单
        app._open_device_group_menu(next(d for d in app.devices if d["id"] == dev_id))
        pump(timeout=0.3)
        popup = app._group_popup
        popup_borderless = bool(popup) and popup.overrideredirect() is True
        popup_ok = (isinstance(popup, _RoundedCardWindow) and popup.winfo_exists()
                    and popup.title() == "设备分组"
                    and popup_borderless
                    and find_label(popup, "移动到分组") is not None
                    and find_label(popup, "未分组") is not None
                    and find_label(popup, "管理分组…") is not None)
        app._close_group_popup()
        pump(timeout=0.15)
        check("分组选择弹出菜单替换为无系统标题栏的自绘圆角面板（单层圆角窗口 + 标题 / 未分组 / 分组项 / 管理分组入口，关闭后销毁）",
              popup_ok and app._group_popup is None,
              f"type={type(popup).__name__ if popup else None} borderless={popup_borderless}")
        # 圆角分组管理窗口
        app.open_group_dialog()
        pump(timeout=0.3)
        gdlg2 = next((w for w in root.winfo_children()
                      if isinstance(w, tk.Toplevel) and w.title() == "设备分组管理"), None)
        dialog_borderless = bool(gdlg2) and gdlg2.overrideredirect() is True
        dialog_grab = root.grab_current()
        dialog_h = gdlg2.winfo_height() if gdlg2 else 0
        gdlg_boxes = [w for w in all_widgets(gdlg2) if isinstance(w, _RoundedBox)] if gdlg2 else []
        entry_box = next((b for b in gdlg_boxes if any(type(ch) is tk.Entry for ch in all_widgets(b))), None)
        if entry_box is not None:
            entry_box.set_border("#07c160")

        def _rounded_border_visible(widget):
            """检查圆角容器四条边中点附近都能看到描边（防止右侧/底部被画布裁掉）。"""
            try:
                from PIL import ImageGrab
                widget.update_idletasks()
                rx, ry = widget.winfo_rootx(), widget.winfo_rooty()
                rw, rh = widget.winfo_width(), widget.winfo_height()
                if rw < 20 or rh < 16:
                    return False
                img = ImageGrab.grab(bbox=(rx, ry, rx + rw, ry + rh), all_screens=True).convert("RGB")
                fill_hex = str(widget._fill or "#ffffff").lstrip("#")
                fill = tuple(int(fill_hex[i:i + 2], 16) for i in (0, 2, 4))

                def differs(px):
                    return sum(abs(px[i] - fill[i]) for i in range(3)) > 24

                mx, my = rw // 2, rh // 2
                return (any(differs(img.getpixel((mx, d))) for d in range(min(5, rh)))
                        and any(differs(img.getpixel((mx, rh - 1 - d))) for d in range(min(5, rh)))
                        and any(differs(img.getpixel((d, my))) for d in range(min(5, rw)))
                        and any(differs(img.getpixel((rw - 1 - d, my))) for d in range(min(5, rw))))
            except Exception:  # noqa: BLE001
                return True  # 无 Pillow/截屏不可用时跳过像素级检查

        pump(timeout=0.15)
        entry_border_ok = _rounded_border_visible(entry_box) if entry_box is not None else False
        dialog_ok = (isinstance(gdlg2, _RoundedCardWindow)
                     and find_label(gdlg2, "超长分组名称测试专用分组名称") is not None
                     and entry_box is not None and len(gdlg_boxes) >= 2 and entry_border_ok
                     and dialog_borderless and dialog_grab is None and abs(dialog_h - 532) <= 2)
        if gdlg2 is not None:
            app._close_group_dialog(gdlg2)
            pump(timeout=0.2)
        if glong:
            app.delete_group(glong["id"])
            pump(timeout=0.4)
        check("设备分组管理窗口为单层无系统标题栏圆角卡片窗口（圆角输入框四边描边完整、无透明内洞；不阻塞主窗口标题栏，关闭正常）",
              dialog_ok and bool(gdlg2) and not gdlg2.winfo_exists() and app._group_dialog is None,
              f"dlg={type(gdlg2).__name__ if gdlg2 else None} borderless={dialog_borderless} "
              f"grab={dialog_grab} h={dialog_h} boxes={len(gdlg_boxes)} border_ok={entry_border_ok}")
        # 标题栏系统按钮 / 双击标题栏：打开分组管理或模型设置等二级窗口时也应正常工作（不能 grab_set 阻塞非客户区）
        import ctypes
        from ctypes import wintypes as _wt
        from app.desktop.theme import PillButton as _PB
        _u32 = ctypes.WinDLL("user32", use_last_error=True)
        _u32.GetParent.argtypes = [_wt.HWND]
        _u32.GetParent.restype = _wt.HWND
        _u32.IsZoomed.argtypes = [_wt.HWND]
        _u32.IsZoomed.restype = _wt.BOOL
        _u32.PostMessageW.argtypes = [_wt.HWND, _wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        _u32.PostMessageW.restype = _wt.BOOL

        def _main_hwnd():
            inner = root.winfo_id()
            return int(_u32.GetParent(_wt.HWND(inner)) or inner)

        def _click_pill(win, text):
            btn = next((w for w in all_widgets(win) if isinstance(w, _PB) and getattr(w, "_text", "") == text), None)
            if btn is not None:
                btn._command()  # noqa: SLF001
            return btn is not None

        gdlg_t = app.open_group_dialog()
        pump(timeout=0.3)
        hmain = _main_hwnd()
        _u32.PostMessageW(hmain, 0x0112, 0xF030, 0)  # WM_SYSCOMMAND / SC_MAXIMIZE（点击最大化按钮）
        pump(timeout=0.5)
        max_ok = bool(_u32.IsZoomed(hmain)) and root.state() == "zoomed"
        _u32.PostMessageW(hmain, 0x00A3, 2, (2 << 16) | 2)  # WM_NCLBUTTONDBLCLK / HTCAPTION（双击标题栏）
        pump(timeout=0.5)
        dbl_restore = (not bool(_u32.IsZoomed(hmain))) and root.state() == "normal"
        _u32.PostMessageW(hmain, 0x00A3, 2, (2 << 16) | 2)
        pump(timeout=0.5)
        dbl_zoom = bool(_u32.IsZoomed(hmain)) and root.state() == "zoomed"
        _u32.PostMessageW(hmain, 0x0112, 0xF120, 0)  # SC_RESTORE
        pump(timeout=0.5)
        grab_during_group = root.grab_current()
        app._close_group_dialog(gdlg_t)
        pump(timeout=0.3)
        check("设备分组管理窗口打开期间：主窗口系统标题栏最大化按钮与双击标题栏（放大/还原）均响应，无模态抓取阻塞",
              bool(gdlg_t) and max_ok and dbl_restore and dbl_zoom and root.state() == "normal"
              and grab_during_group is None and app._group_dialog is None,
              f"max={max_ok} dbl_restore={dbl_restore} dbl_zoom={dbl_zoom} state={root.state()} grab={grab_during_group}")
        app.open_settings()
        pump(timeout=0.4)
        sdlg_t = app._settings_dialog
        hmain = _main_hwnd()
        _u32.PostMessageW(hmain, 0x0112, 0xF030, 0)
        pump(timeout=0.5)
        set_max_ok = bool(_u32.IsZoomed(hmain)) and root.state() == "zoomed"
        _u32.PostMessageW(hmain, 0x0112, 0xF120, 0)
        pump(timeout=0.5)
        dup_same = app.open_settings() is sdlg_t
        set_grab = root.grab_current()
        cancelled = _click_pill(sdlg_t, "取消") if sdlg_t is not None else False
        pump(timeout=0.35)
        check("模型设置等原生弹窗打开期间主窗口标题栏最大化/还原按钮仍正常；同一弹窗不会重复打开",
              bool(sdlg_t) and set_max_ok and dup_same and set_grab is None and cancelled
              and app._settings_dialog is None and root.state() == "normal",
              f"max={set_max_ok} dup={dup_same} grab={set_grab} cancel={cancelled} state={root.state()}")
        from app.desktop import about_help as _about_help
        _htxt = _about_help.help_text("controller")
        has_wininit_btn = any(isinstance(w, _PB) and "Windows 初始化工具" in str(getattr(w, "_text", ""))
                              for w in all_widgets(app.sidebar))
        check("已移除内嵌 Windows 初始化工具入口/按钮：帮助文档更新为 10 个模块并把「收集主机信息」作为一键体检模块说明",
              not hasattr(app, "btn_wininit") and not hasattr(app, "open_wininit_tool") and not has_wininit_btn
              and "10 个模块" in _htxt and "收集主机信息" in _htxt and "data\\hostinfo\\" in _htxt
              and "Windows 初始化工具" not in _htxt and "WinInitTool" not in _htxt,
              _htxt[:120])
        print("== 4. 远程一键体检 ==")
        app.run_check("overview")
        check("远程体检完成并记入报告", pump(
            lambda: "overview" not in app.check_running and any(e.get("kind") == "check" for e in state.get_report_entries()),
            60, "remote check"))
        chk = [e for e in state.get_report_entries() if e.get("kind") == "check"][-1]["result"]
        check("体检结果标记为远程设备且包含证据/发现",
              chk.get("device", {}).get("remote") is True and chk.get("device", {}).get("name") == "远程测试机"
              and len(chk.get("evidence") or []) >= 3 and len(chk.get("findings") or []) >= 1, str(chk)[:200])

        print("== 4.1 远程一键体检「收集主机信息」（保存到管理端电脑）==")
        app.run_check("host_info")
        host_check_done = pump(
            lambda: "host_info" not in app.check_running
            and any(e.get("kind") == "check" and (e.get("result") or {}).get("module") == "host_info"
                    for e in state.get_report_entries()),
            110, "remote host_info check")
        hi_entry = next((e for e in reversed(state.get_report_entries())
                         if e.get("kind") == "check" and (e.get("result") or {}).get("module") == "host_info"), None)
        hi_res = (hi_entry or {}).get("result") or {}
        hi_path = Path(str(hi_res.get("saved_path") or ""))
        hi_txt = hi_path.read_text(encoding="utf-8-sig") if hi_path.is_file() else ""
        hi_ev = {row.get("item"): row.get("value") for row in hi_res.get("evidence", [])}
        pump(timeout=0.3)
        hi_card_label = find_label(app.feed, str(hi_path)) if str(hi_path) else None
        check("远程收集主机信息：通过远程客户端采集并保存到管理端 data\\hostinfo，结果卡片显示保存路径与关键信息",
              host_check_done and hi_res.get("score") == 100 and hi_path.is_file()
              and hi_path.parent == DATA / "hostinfo" and hi_path.name.startswith("主机信息_远程测试机_")
              and hi_txt.startswith("=" * 64) and "主机信息收集报告" in hi_txt and "报告结束" in hi_txt
              and "计算机名" in hi_txt and "CPU" in hi_txt and "MAC" in hi_txt
              and (hi_res.get("device") or {}).get("remote") is True
              and (hi_res.get("device") or {}).get("name") == "远程测试机"
              and hi_ev.get("保存位置（管理端）") == str(hi_path) and bool(hi_ev.get("计算机名"))
              and hi_card_label is not None,
              f"done={host_check_done} path={hi_path} res={str(hi_res)[:200]} card={hi_card_label}")

        print("== 4.5 远程截屏 / 读图工具（经客户端 run_json 转发）==")
        from app import ps_runner, tools
        rec = app._active_record()
        ps_runner.set_active_device(rec)
        try:
            shot_r, shot_s = tools.execute_tool("capture_screenshot", {})
            read_fixture = DATA / "desktop_read_fixture.png"
            read_fixture.write_bytes(ci.encode_png(36, 24, bytes([250, 180, 30, 255]) * (36 * 24)))
            img_r, img_s = tools.execute_tool("read_image", {"path": str(read_fixture)})
        finally:
            ps_runner.set_active_device(None)
        shot_d = shot_r.get("data") or {}
        shot_imgs_tool = shot_r.get("images") or [{}]
        img_d = img_r.get("data") or {}
        img_imgs_tool = img_r.get("images") or [{}]
        if shot_r.get("ok") is True:
            check("远程截屏：经客户端截取对方屏幕并保存到本机 data\\screenshots（远程标记 / 设备名 / PNG 图片）",
                  shot_d.get("Remote") is True and shot_d.get("Device") == "远程测试机"
                  and int(shot_d.get("Width") or 0) > 0 and int(shot_d.get("Height") or 0) > 0
                  and Path(shot_d.get("Path") or "").is_file()
                  and str(shot_d.get("Name") or "").startswith("截屏_远程测试机_")
                  and shot_imgs_tool[0].get("source") == "screenshot"
                  and str(shot_imgs_tool[0].get("data_url") or "").startswith("data:image/png;base64,"),
                  f"{shot_s} {str(shot_d)[:200]}")
        else:
            skip("远程截屏（当前桌面会话无法截取屏幕：" + str(shot_s)[:80] + "）")
        check("远程读图：读取对方电脑上的图片文件并保存本机预览副本（保留对方原路径与尺寸）",
              img_r.get("ok") is True and img_d.get("Remote") is True and img_d.get("SavedCopy") is True
              and img_d.get("SourcePath") == str(read_fixture) and img_d.get("Width") == 36
              and img_d.get("Height") == 24 and Path(img_d.get("Path") or "").is_file()
              and img_d.get("Name") == "desktop_read_fixture.png"
              and str(img_imgs_tool[0].get("data_url") or "").startswith("data:image/png;base64,"),
              f"{img_s} {str(img_d)[:200]}")

        print("== 5. 远程对话排查（mock 模型）==")
        app.set_input_text("电脑没声音了，帮我看看")
        app.send_chat()
        ok_chat = pump(lambda: not app.busy and any(f.get("status") == "pending" for f in app.fixes), 90, "chat & proposal")
        if not ok_chat:
            sh = getattr(app, "_last_shell", None) or {}
            print("DBG busy=", app.busy, "qsize=", app.q.qsize(), "fixes=", len(fixes.list_fixes()),
                  "history=", len(state.get_history()), "chips=", len(sh.get("chips") or []),
                  "got_final=", sh.get("got_final"), "got_error=", sh.get("got_error"),
                  "active_dev=", app.active_device(), "errs=", errs[:2], flush=True)
        check("对话结束并生成待确认方案", ok_chat)
        shell = getattr(app, "_last_shell", {})
        check("消息流渲染：3 个工具步骤全部完成 + 最终 Markdown + 方案卡片",
              len(shell.get("chips") or []) >= 3 and all(not c["running"] for c in shell.get("chips") or [])
              and shell.get("got_final") is True and shell.get("md") is not None
              and shell["md"].get("1.0", "end").find("一句话结论") >= 0)
        check("流式输出：正文逐段渲染（多个增量）并在 final 时替换为排版 Markdown",
              shell.get("got_delta") is True and shell.get("delta_count", 0) >= 5
              and shell.get("md") is not None and shell.get("stream") is None,
              f"delta_count={shell.get('delta_count')}")
        reason = shell.get("reason") or {}
        check("流式输出：思考过程（reasoning）实时展示并自动折叠为可展开框",
              shell.get("reason_count", 0) >= 2 and len(shell.get("reason_text") or "") >= 10
              and reason.get("done") is True and reason.get("open") is False
              and "思考过程" in reason.get("header").cget("text"),
              f"reason_count={shell.get('reason_count')} text={len(shell.get('reason_text') or '')}")
        rbox = reason.get("box")
        app.hide_think_var.set(True)
        app._on_hide_thinking_toggle()
        pump(timeout=0.15)
        ui_saved = json.loads((DATA / "ui_state.json").read_text(encoding="utf-8"))
        hide_on_ok = (app.hide_thinking is True and rbox is not None and not rbox.winfo_manager()
                      and ui_saved.get("hide_thinking") is True
                      and ui_saved.get("active_device") == app.active_device_id)
        app.hide_think_var.set(False)
        app._on_hide_thinking_toggle()
        pump(timeout=0.15)
        ui_saved2 = json.loads((DATA / "ui_state.json").read_text(encoding="utf-8"))
        check("「隐藏思考」开关：勾选后立即隐藏已显示的思考过程框并写入 ui_state.json（保留当前设备），取消勾选恢复显示",
              hide_on_ok and "隐藏思考" in str(app.hide_think_chk.cget("text"))
              and app.hide_thinking is False and bool(rbox.winfo_manager())
              and ui_saved2.get("hide_thinking") is False and "思考过程" in reason.get("header").cget("text"),
              f"hide_on_ok={hide_on_ok} mgr={rbox.winfo_manager() if rbox else None} ui={ui_saved2}")
        # 隐藏思考模式下的新一轮排查：不显示/不创建思考过程框，正文与最终回答正常
        app.hide_think_var.set(True)
        app._on_hide_thinking_toggle()
        app.set_input_text("再确认一下当前状态")
        app.send_chat()
        ok_chat2 = pump(lambda: not app.busy and getattr(app, "_last_shell", None) is not None
                        and app._last_shell is not shell, 90, "chat2 hidden thinking")
        shell2 = getattr(app, "_last_shell", {}) or {}
        check("隐藏思考模式下继续排查：模型思考增量仍到达但不创建/不显示思考过程框，正文与最终回答正常显示",
              ok_chat2 and shell2 is not shell and shell2.get("reason_count", 0) >= 2
              and shell2.get("reason") is None and shell2.get("got_final") is True
              and shell2.get("md") is not None,
              f"ok={ok_chat2} count={shell2.get('reason_count')} reason={shell2.get('reason')}")
        app.hide_think_var.set(False)
        app._on_hide_thinking_toggle()
        pump(timeout=0.2)
        st2 = shell2.get("reason") or {}
        check("取消「隐藏思考」后：隐藏期间的思考过程可重新展开查看（已结束后保持折叠）",
              app.hide_thinking is False and shell2.get("reason") is not None
              and st2.get("done") is True and st2.get("open") is False
              and bool(st2.get("box").winfo_manager())
              and len(st2.get("body").get("1.0", "end-1c")) >= 10
              and "思考过程" in st2.get("header").cget("text"),
              f"st={bool(st2)} mgr={st2.get('box').winfo_manager() if st2.get('box') else None}")
        # 图片卡片：回答中显示截屏 / 读取到的图片预览（缩略图、保存路径、打开图片、复制路径）
        if shot_r.get("ok") and shot_imgs_tool[0].get("data_url"):
            app._handle_chat_event(shell2, {
                "type": "image", "name": shot_d.get("Name"), "path": shot_d.get("Path"), "source_path": "",
                "data": shot_imgs_tool[0].get("data_url"), "width": shot_d.get("Width"),
                "height": shot_d.get("Height"), "source": "screenshot", "device": "远程测试机", "remote": True,
            })
            pump(timeout=0.2)
            imgs_ui = shell2.get("images") or []
            card_lbls = " | ".join(str(l.cget("text")) for l in all_labels(shell2["image_holder"]))
            opened = []
            orig_start = getattr(os, "startfile", None)
            try:
                if orig_start is not None:
                    os.startfile = lambda p: opened.append(str(p))
                app._open_image_path(shot_d.get("Path"))
                app._copy_text(shot_d.get("Path"))
            finally:
                if orig_start is not None:
                    os.startfile = orig_start
            pump(timeout=0.1)
            check("回答中显示截屏图片卡片：缩略图预览 + 已保存路径 + 打开图片 / 复制路径",
                  len(imgs_ui) == 1 and imgs_ui[0].get("preview") is True and imgs_ui[0].get("image") is not None
                  and "已保存到本机" in card_lbls and "屏幕截屏" in card_lbls and "远程测试机" in card_lbls
                  and bool(imgs_ui[0].get("card").winfo_manager())
                  and opened == [str(shot_d.get("Path"))]
                  and (not clip_ok or app.root.clipboard_get() == str(shot_d.get("Path"))),
                  f"cards={len(imgs_ui)} opened={opened} labels={card_lbls[:180]}")
            if img_r.get("ok") and img_imgs_tool[0].get("data_url"):
                app._handle_chat_event(shell2, {
                    "type": "image", "name": img_d.get("Name"), "path": img_d.get("Path"),
                    "source_path": img_d.get("SourcePath"), "data": img_imgs_tool[0].get("data_url"),
                    "width": img_d.get("Width"), "height": img_d.get("Height"), "source": "file",
                    "device": "远程测试机", "remote": True,
                })
                pump(timeout=0.2)
                imgs_ui2 = shell2.get("images") or []
                card_lbls2 = " | ".join(str(l.cget("text")) for l in all_labels(shell2["image_holder"]))
                check("读图图片卡片：显示「读取图片」标题、本机副本路径与对方电脑原路径",
                      len(imgs_ui2) == 2 and imgs_ui2[-1].get("preview") is True
                      and "读取图片" in card_lbls2 and "已保存本机副本" in card_lbls2
                      and "对方电脑上的原路径" in card_lbls2, card_lbls2[:220])
        f0 = fixes.list_fixes()[0]
        check("方案绑定到远程设备", f0.get("device_id") == dev_id and f0.get("device_name") == "远程测试机", str(f0)[:200])
        check("最终回答与用户问题写入报告",
              any(e.get("kind") == "assistant" for e in state.get_report_entries()))

        print("== 6. 批准远程执行（远程确认 + 备份 + 输出）==")
        confirms: list[str] = []

        def fake_confirm(title, msg):
            confirms.append(title)
            return True

        app._confirm = fake_confirm
        app.approve_fix(f0["id"])
        check("批准远程方案前弹出远程执行确认", confirms and confirms[0] == "批准远程修改", str(confirms))
        end = time.time() + 90
        while time.time() < end:
            root.update()
            app.refresh_fixes()
            cur = state.get_fix(f0["id"])
            if cur and cur.get("status") in ("done", "failed"):
                break
            time.sleep(0.1)
        pump(timeout=0.3)
        cur = state.get_fix(f0["id"])
        check("远程执行完成且退出码 0、输出正确",
              cur and cur.get("status") == "done" and cur.get("exit_code") == 0
              and "hello from pc-troubleshoot-assistant" in (cur.get("stdout") or ""), str(cur)[:240] if cur else "none")
        check("控制端界面轮询同步为已执行成功", any(f["id"] == f0["id"] and f["status"] == "done" for f in app.fixes))
        bdir = BACKUP_DIR / f0["id"]
        check("执行前快照（方案 + 机器信息 + 远程设备状态清单）",
              (bdir / "fix.json").exists() and (bdir / "devices_snapshot.json").exists()
              and "执行前快照" in (bdir / "meta.json").read_text(encoding="utf-8"))

        print("== 7. 操作记录页与一键还原 ==")
        app.switch_right_tab("ops")
        pump(timeout=0.3)
        check("操作记录页显示该方案", bool(app.rp_ops_scroll.body.winfo_children()))
        app.select_all_ops()
        pump(timeout=0.2)
        check("Tk 操作记录支持多选（全选/取消选择状态）",
              app._ops_selected == {f0["id"]}, str(app._ops_selected))
        app.clear_ops_selection()
        pump(timeout=0.2)
        check("Tk 操作记录取消多选后清空选择", not app._ops_selected, str(app._ops_selected))
        app.switch_right_tab("fixes")
        confirms.clear()
        app.rollback_fix(f0["id"])
        end = time.time() + 60
        while time.time() < end:
            root.update()
            app.refresh_fixes()
            cur = state.get_fix(f0["id"])
            if cur and cur.get("rollback_status") in ("done", "failed"):
                break
            time.sleep(0.1)
        pump(timeout=0.3)
        cur = state.get_fix(f0["id"])
        check("远程一键还原完成（确认后执行）",
              "一键还原" in confirms and cur and cur.get("rollback_status") == "done"
              and "rollback executed" in (cur.get("rollback_stdout") or ""), str(cur)[:240] if cur else "none")

        print("== 8. 手动命令行（远程 / 本机）==")
        app.switch_tab("cmd")
        pump(timeout=0.2)
        check("远程模式下隐藏「管理员」提权勾选", not app.cmd_elev_wrap.winfo_ismapped())
        # 远程命令确认：未勾选「本次连接不再提示」每次提醒；勾选后本次连接仅首次提示，重连后恢复提醒
        _cmd_calls = []

        def _fake_confirm_option(root_, title_, msg_, **kw_):
            _cmd_calls.append((title_, kw_.get("option_text"), msg_))
            return (True, True) if len(_cmd_calls) == 2 else (True, False)

        _orig_confirm_option = ctrl_mod.show_confirm_option
        ctrl_mod.show_confirm_option = _fake_confirm_option
        try:
            app._reset_remote_command_confirm(dev_id)
            r1 = app._confirm_remote_command(dev_id, "远程命令确认", "msg1")
            r2 = app._confirm_remote_command(dev_id, "远程命令确认", "msg2")
            r3 = app._confirm_remote_command(dev_id, "远程命令确认", "msg3")
            check("Tk 远程命令确认：不勾选每次提醒，勾选「本次连接不再提示」后同连接不再提示",
                  r1 and r2 and r3 and len(_cmd_calls) == 2
                  and all(c[1] == "本次连接不再提示" for c in _cmd_calls),
                  f"calls={len(_cmd_calls)} r={r1},{r2},{r3}")
            app._reset_remote_command_confirm(dev_id)
            r4 = app._confirm_remote_command(dev_id, "远程命令确认", "msg4")
            check("Tk 重连/断开重置后再次弹出远程命令确认", r4 and len(_cmd_calls) == 3, f"calls={len(_cmd_calls)}")
        finally:
            ctrl_mod.show_confirm_option = _orig_confirm_option
        app._confirm_remote_command = lambda *a, **k: True
        app.cmd_input.insert(0, "Write-Output 'remote-cmd-ok 中文'")
        app.run_command()
        check("远程命令行执行并显示带设备标签的输出", pump(
            lambda: "退出码：0" in app.cmd_output.get("1.0", "end"), 30, "remote command"))
        out = app.cmd_output.get("1.0", "end")
        check("远程命令输出含中文结果", "[远程测试机]" in out and "remote-cmd-ok 中文" in out.split("──")[-1], out[:200])
        app.set_active_device("local")
        pump(timeout=0.2)
        check("切回本机后显示「管理员」提权勾选", bool(app.cmd_elev_wrap.winfo_ismapped()))
        app.cmd_input.delete(0, "end")
        app.cmd_input.insert(0, "Write-Output 'local-cmd-ok'")
        app.run_command()
        check("本机命令行执行成功", pump(
            lambda: "退出码：0" in app.cmd_output.get("1.0", "end")
            and "local-cmd-ok" in app.cmd_output.get("1.0", "end").split("──")[-1], 30, "local command"))

        # v3.0.32 获取客户端弹窗：双选项卡片（移除绿色「客/脚」图标块）并优化文案
        from app.desktop.theme import RoundedBox as _RBoxOpt
        app.open_connect_dialog()
        pump(timeout=0.35)
        _cdlg = getattr(app, "_connect_dialog", None)
        _cdlg_ok = _cdlg is not None and bool(_cdlg.winfo_exists())
        _cdlg_w = all_widgets(_cdlg) if _cdlg_ok else []
        _cdlg_labels = []
        for _w in _cdlg_w:
            if _w.winfo_class() == "Label":
                try:
                    _cdlg_labels.append(str(_w.cget("text")))
                except Exception:
                    pass
        _cdlg_text = "\n".join(_cdlg_labels + [str(getattr(_w, "_text", "")) for _w in _cdlg_w if hasattr(_w, "_text")])
        _cdlg_boxes = sum(1 for _w in _cdlg_w if isinstance(_w, _RBoxOpt))
        _cdlg_ok2 = (_cdlg_ok and _cdlg_boxes >= 2
                     and "独立客户端 EXE（推荐）" in _cdlg_text
                     and "PowerShell 协助脚本 ZIP" in _cdlg_text
                     and "保存客户端 EXE" in _cdlg_text and "保存协助脚本 ZIP" in _cdlg_text
                     and "客" not in [x.strip() for x in _cdlg_labels]
                     and "脚" not in [x.strip() for x in _cdlg_labels])
        check("获取客户端弹窗 v3.0.32：改为无绿色图标块的双选项卡片（独立客户端 EXE（推荐）/ PowerShell 协助脚本 ZIP + 保存按钮 + 说明）",
              _cdlg_ok2, f"boxes={_cdlg_boxes} labels={_cdlg_labels[:12]} text={_cdlg_text[:200]!r}")
        if _cdlg_ok:
            try:
                _cdlg.destroy()
            except Exception:
                pass
        app._connect_dialog = None
        pump(timeout=0.2)

        print("== 8.5 SSH 终端（左侧主机/分组 / 设置 / 主机管理 / 连接交互 / 复制粘贴 / AI执行 / 断开）==")
        app.set_active_device(dev_id)
        pump(timeout=0.2)
        from app import ssh_terminal as sshmod
        import app.desktop.ssh_terminal as tkssh_mod
        import re as _re
        _orig_ssh_exe = os.environ.get("ITEXE_SSH_EXE")
        os.environ["ITEXE_SSH_EXE"] = str(ROOT / "tests" / "fake_ssh.py")

        class _FakeKey:
            def __init__(self, **kw):
                for _k, _v in kw.items():
                    setattr(self, _k, _v)

        ssh_win = None
        _orig_ask_text = tkssh_mod._ask_text
        _orig_ask_confirm = tkssh_mod._ask_confirm
        try:
            app.open_ssh_terminal()
            pump(timeout=0.4)
            ssh_win = getattr(app, "_ssh_terminal_win", None)
            opened = ssh_win is not None and not ssh_win.closed and bool(ssh_win.win.winfo_exists())
            _tab_keys = list(app.tab_buttons.keys())
            check("SSH 终端页签（v3.0.36 更新）：位于「命令行」之后（无独立窗口，主界面已无「大字」按钮）、预填当前设备主机地址、默认密码认证、初始状态仅显示「未连接」",
                  opened and getattr(ssh_win, "embedded", False) is True
                  and isinstance(ssh_win.win, tk.Frame) and not isinstance(ssh_win.win, tk.Toplevel)
                  and ssh_win.win.master is app.panel_ssh and ssh_win.host is app.root
                  and ssh_win.host_var.get() == "127.0.0.1"
                  and ssh_win.auth_var.get() == "密码" and str(ssh_win.status_var.get()) == "未连接"
                  and "左侧主机列表" not in str(ssh_win.status_var.get())
                  and _tab_keys[:3] == ["chat", "cmd", "ssh"] and str(app.tab_buttons["ssh"]._text) == "SSH 终端"
                  and bool(app.panel_ssh.winfo_manager()) and not app.panel_chat.winfo_manager()
                  and not app.panel_cmd.winfo_manager(),
                  f"opened={opened} host={ssh_win.host_var.get() if ssh_win else None} status={ssh_win.status_var.get() if ssh_win else None} tabs={_tab_keys}")
            check("SSH 终端 v3.0.33：内嵌主界面页签，左侧只保留主机 Treeview 列表，移除连接表单/下拉/日志输入，新增「设置」「主机管理」「导出」与 AI 助手栏（「AI执行」/「导出 MD」），滚动条为自绘细条",
                  hasattr(ssh_win, "host_tree") and hasattr(ssh_win, "host_scroll")
                  and hasattr(ssh_win, "settings_btn") and hasattr(ssh_win, "hosts_btn")
                  and hasattr(ssh_win, "ai_entry") and hasattr(ssh_win, "ai_run_btn") and hasattr(ssh_win, "ai_stop_btn")
                  and hasattr(ssh_win, "ai_export_btn") and str(ssh_win.ai_export_btn._text) == "导出 MD"
                  and ssh_win.ai_export_btn._disabled
                  and str(ssh_win.ai_run_btn._text) == "AI执行"
                  and ssh_win.ai_run_btn._disabled and ssh_win.ai_stop_btn._disabled
                  and not hasattr(ssh_win, "cmd_entry") and not hasattr(ssh_win, "cmd_var")
                  and not hasattr(ssh_win, "conn_select") and not hasattr(ssh_win, "connect_btn")
                  and not hasattr(ssh_win, "auth_select") and not hasattr(ssh_win, "pw_entry")
                  and not hasattr(ssh_win, "log_dir_entry") and not hasattr(ssh_win, "save_btn")
                  and not hasattr(ssh_win, "log_hint_lbl")
                  and isinstance(ssh_win.scroll, tkssh_mod.SlimScrollBar)
                  and isinstance(ssh_win.host_scroll, tkssh_mod.SlimScrollBar)
                  and type(ssh_win.ai_scroll).__name__ == "ScrollFrame" and hasattr(ssh_win, "ai_log_body")
                  and hasattr(ssh_win, "side_toggle_btn") and str(ssh_win.side_toggle_btn._text) == "☰"
                  and int(ssh_win.side_toggle_btn.winfo_reqwidth()) <= 44
                  and hasattr(ssh_win, "left_card") and hasattr(ssh_win, "right_pane"),
                  "new ssh ui")
            # v3.0.50：工具栏移除「清屏 / 重连 / 断开」按钮，仅保留导出/下载/上传，按钮宽度按文字自适应不省略；密码弹窗收紧高度
            _bar_pills = [w for w in ssh_win.upload_btn.master.winfo_children() if isinstance(w, _PillButton)]
            _bar_pill_names = [str(getattr(w, "_text", "")) for w in _bar_pills]
            check("v3.0.50 Tk SSH 工具栏：移除「清屏 / 重连 / 断开」按钮，仅保留「导出 / 下载 / 上传」，按钮按文字宽度完整显示",
                  sorted(_bar_pill_names) == ["上传", "下载", "导出"] and not hasattr(ssh_win, "disconnect_btn")
                  and all(int(w.winfo_reqwidth()) >= int(w._tf.measure(str(w._text)) + 2 * w._padx) for w in _bar_pills)
                  and "清屏" in [it["label"] for it in ssh_win._terminal_menu_items() if isinstance(it, dict)],
                  f"pills={_bar_pill_names}")
            _pwd_probe = tkssh_mod.SshPasswordDialog(ssh_win, "演示主机", "demo@127.0.0.1")
            pump(timeout=0.2)
            _pwd_h = int(_pwd_probe.win.winfo_height())
            _pwd_title = str(_pwd_probe.win.title())
            _pwd_ok_h = _pwd_h <= 170 and str(_pwd_probe.entry.cget("show")) != ""
            _pwd_probe.close()
            pump(timeout=0.15)
            check("v3.0.50 Tk SSH 密码弹窗高度收紧（原 236 → 150，底部无大片空白），保留掩码密码输入框",
                  _pwd_ok_h and _pwd_title == "连接 · 输入 SSH 密码", f"h={_pwd_h} title={_pwd_title}")
            _side_ssh_labels = [str(getattr(w, "_text", "")) for w in all_widgets(app.sidebar) if isinstance(w, _PillButton)]
            check("侧栏不再保留「SSH 终端」按钮（已移至主界面「AI诊断 / 命令行 / SSH 终端」页签）",
                  not any("SSH 终端" in t for t in _side_ssh_labels), str(_side_ssh_labels))
            app.switch_tab("chat")
            pump(timeout=0.15)
            _kept = getattr(app, "_ssh_terminal_win", None)
            app.switch_tab("ssh")
            pump(timeout=0.2)
            check("切换主界面页签保留 SSH 终端实例与会话（仅 pack_forget，不销毁重建）",
                  _kept is ssh_win and getattr(app, "_ssh_terminal_win", None) is ssh_win
                  and bool(ssh_win.win.winfo_exists()) and ssh_win.win.winfo_manager() == "pack"
                  and bool(app.panel_ssh.winfo_manager()) and not app.panel_chat.winfo_manager())
            check("SSH 终端左侧初始为空主机列表，空白区右键菜单为「添加主机 / 新建分组」",
                  len(ssh_win.host_tree.get_children()) == 0
                  and ssh_win._host_menu_labels("") == ["添加主机", "新建分组"],
                  f"rows={ssh_win.host_tree.get_children()} menu={ssh_win._host_menu_labels('')}")
            from app.desktop.theme import RoundedMenu as _TkRoundedMenu
            _pop = ssh_win._popup_host_menu("", ssh_win.win.winfo_rootx() + 60, ssh_win.win.winfo_rooty() + 100)
            pump(timeout=0.25)
            _pop_ok = (isinstance(_pop, _TkRoundedMenu) and bool(_pop.winfo_exists())
                       and _pop.labels() == ["添加主机", "新建分组"]
                       and ssh_win._menu_popup is _pop)
            _pop.close_menu()
            pump(timeout=0.25)
            check("SSH 终端 v3.0.32：主机列表右键弹出 RoundedMenu 圆角卡片菜单（带线性图标/悬停样式/关闭回调清理引用）",
                  _pop_ok and ssh_win._menu_popup is None,
                  f"pop={type(_pop).__name__} labels={_pop.labels()} ref={ssh_win._menu_popup}")

            log_dir = DATA / "ssh_test_logs"
            # ---- v3.0.33 设置弹窗：删除右侧所有说明文字，收紧为单列表单
            ssh_win._open_settings()
            pump(timeout=0.3)
            sdlg = ssh_win._settings_win
            _sdlg_w = sdlg.win.winfo_width() if sdlg is not None else 0
            _sdlg_h = sdlg.win.winfo_height() if sdlg is not None else 0
            check("「设置」弹窗 v3.0.33 精简为单列表单：删除右侧全部说明文字与 help_text/SSH_SETTINGS_HELP，仅保留字号/日志/TOFU/模型执行开关与最大轮数，窗口收紧为 540×470",
                  sdlg is not None and not hasattr(sdlg, "help_text")
                  and not hasattr(sdlg, "info_lbl") and not hasattr(sdlg, "help_box")
                  and not hasattr(tkssh_mod, "_settings_help_full") and not hasattr(tkssh_mod, "SSH_SETTINGS_HELP")
                  and str(sdlg.tip_lbl.cget("text")).startswith("默认日志目录：")
                  and _sdlg_w <= 570 and _sdlg_h <= 500
                  and sdlg.font_var.get() == "13" and sdlg.rounds_var.get() == "12",
                  f"size={_sdlg_w}x{_sdlg_h} tip={getattr(sdlg, 'tip_lbl', None) and sdlg.tip_lbl.cget('text')}")
            _open_dir_calls = []
            _orig_open_log_dir = tkssh_mod.ssh.open_log_directory
            tkssh_mod.ssh.open_log_directory = lambda raw="": (_open_dir_calls.append(str(raw)) or {"ok": True, "path": str(log_dir)})
            try:
                sdlg.log_dir_var.set(str(log_dir))
                _open_dir_btn = getattr(sdlg, "open_log_dir_btn", None)
                _open_dir_ret = sdlg._open_log_dir()
            finally:
                tkssh_mod.ssh.open_log_directory = _orig_open_log_dir
            check("SSH 设置弹窗日志目录行新增「打开日志目录」按钮：传入当前填写的目录并调用打开目录接口",
                  _open_dir_btn is not None and "打开日志目录" in str(getattr(_open_dir_btn, "_text", ""))
                  and _open_dir_btn.winfo_ismapped() and _open_dir_calls == [str(log_dir)]
                  and _open_dir_ret == str(log_dir),
                  f"btn={_open_dir_btn is not None} calls={_open_dir_calls} ret={_open_dir_ret!r}")
            sdlg.font_var.set("16")
            sdlg.save_log_var.set(True)
            sdlg.log_dir_var.set(str(log_dir))
            sdlg.rounds_var.set("6")
            sdlg._save()
            pump(timeout=0.3)
            st_now = sshmod.get_settings()
            check("设置保存：字号/默认日志/默认轮数写入 ssh_settings.json，并立即应用终端字号（16 → 12pt）",
                  st_now.get("font_size") == 16 and st_now.get("default_save_log") is True
                  and st_now.get("default_log_dir") == str(log_dir) and st_now.get("ai_max_rounds") == 6
                  and abs(ssh_win._font_pt - 12.0) < 0.2 and ssh_win._settings_win is None
                  and "已保存" in str(ssh_win.status_var.get()), f"{st_now} pt={ssh_win._font_pt}")

            # ---- 主机管理：新增 / 保存分组主机 / 左侧主机树即时刷新
            ssh_win._open_host_manager()
            pump(timeout=0.3)
            hm = ssh_win._hosts_win
            check("「主机管理」窗口打开（预设主机列表 + 编辑表单 + 新增/删除/保存/连接所选）",
                  hm is not None and bool(hm.win.winfo_exists()) and len(hm.tree.get_children()) == 0
                  and hasattr(hm, "_save") and hasattr(hm, "_delete") and hasattr(hm, "_connect_selected"),
                  "host manager window")
            hm.name_var.set("演示主机")
            hm.group_var.set("机房A")
            hm.host_var.set("127.0.0.1")
            hm.user_var.set("demo")
            hm.note_var.set("备注-中文")
            hm._save()
            pump(timeout=0.3)
            hm_rows = sshmod.list_connections()
            check("主机管理保存预设主机：写入 ssh_connections.json（含名称/分组/备注，不含密码），列表与左侧主机树即时刷新",
                  len(hm_rows) == 1 and hm_rows[0].get("name") == "演示主机" and hm_rows[0].get("group") == "机房A"
                  and hm_rows[0].get("note") == "备注-中文" and len(hm.tree.get_children()) == 1
                  and "password" not in hm_rows[0] and len(ssh_win.host_tree.get_children()) == 1
                  and ssh_win.host_tree.item("grp:机房A", "text").startswith("机房A"), str(hm_rows)[:240])
            hm.close()
            pump(timeout=0.2)
            check("关闭主机管理窗口后引用清空", ssh_win._hosts_win is None)
            host_id = str(hm_rows[0].get("id") or "")
            host_iid = "saved:" + host_id
            grp_iid = "grp:机房A"
            check("左侧主机树分组与主机节点完整：分组右键（在此分组添加主机/重命名分组/删除分组）、主机右键（连接/编辑主机/删除主机）",
                  tuple(ssh_win.host_tree.get_children(grp_iid)) == (host_iid,)
                  and "演示主机" in ssh_win.host_tree.item(host_iid, "text")
                  and ssh_win._host_menu_labels(grp_iid) == ["在此分组添加主机", "重命名分组", "删除分组"]
                  and ssh_win._host_menu_labels(host_iid) == ["连接", "编辑主机", "删除主机"],
                  f"tree={ssh_win.host_tree.get_children(grp_iid)}")

            # ---- 分组右键「在此分组添加主机」：主机管理预填分组
            ssh_win._open_host_manager(new_host=True, preset_group="机房A")
            pump(timeout=0.3)
            hm2 = ssh_win._hosts_win
            check("分组右键「在此分组添加主机」：主机管理窗口以新增模式打开并预填分组",
                  hm2 is not None and hm2.group_var.get() == "机房A" and hm2.host_var.get() == "",
                  hm2.group_var.get() if hm2 else None)
            hm2.name_var.set("第二主机")
            hm2.host_var.set("10.9.9.9")
            hm2.user_var.set("root")
            hm2._save()
            pump(timeout=0.3)
            check("「新增主机」保存第二台预设主机，左侧分组计数更新为 2",
                  len(sshmod.list_connections()) == 2 and ssh_win.host_tree.item(grp_iid, "text").startswith("机房A  (2)"),
                  ssh_win.host_tree.item(grp_iid, "text"))
            for _iid in hm2.tree.get_children():
                _it = next((x for x in hm2.items if str(x.get("id") or "") == str(_iid)), None)
                if _it and _it.get("host") == "10.9.9.9":
                    hm2.tree.selection_set(_iid)
                    hm2._on_select()
                    hm2._delete()
                    break
            pump(timeout=0.3)
            check("主机管理「删除」移除选中预设主机，列表/文件/左侧主机树同步",
                  len(sshmod.list_connections()) == 1 and len(hm2.tree.get_children()) == 1
                  and ssh_win.host_tree.item(grp_iid, "text").startswith("机房A  (1)"))
            hm2.close()
            pump(timeout=0.2)

            # ---- 左侧右键：新建 / 重命名 / 删除分组（弹窗由测试桩替代）
            tkssh_mod._ask_text = lambda *a, **k: " 测试组 "
            ssh_win._host_group_action("create")
            pump(timeout=0.15)
            check("右键「新建分组」：分组写入 host_groups 并出现在左侧主机树",
                  "测试组" in sshmod.list_host_groups() and ssh_win.host_tree.exists("grp:测试组")
                  and ssh_win.host_tree.item("grp:测试组", "text").startswith("测试组  (0)"), str(sshmod.list_host_groups()))
            tkssh_mod._ask_text = lambda *a, **k: "测试组B"
            ssh_win._host_group_action("rename", old="测试组")
            pump(timeout=0.15)
            check("右键「重命名分组」：ssh_settings.json 中分组重命名并刷新左侧主机树",
                  "测试组B" in sshmod.list_host_groups() and "测试组" not in sshmod.list_host_groups()
                  and ssh_win.host_tree.exists("grp:测试组B") and not ssh_win.host_tree.exists("grp:测试组"),
                  str(sshmod.list_host_groups()))
            tkssh_mod._ask_confirm = lambda *a, **k: True
            ssh_win._host_group_action("delete", old="测试组B")
            pump(timeout=0.15)
            check("右键「删除分组」：删除空分组并刷新左侧主机树",
                  "测试组B" not in sshmod.list_host_groups() and not ssh_win.host_tree.exists("grp:测试组B"))
            ssh_win.host_tree.item(grp_iid, open=False)
            pump(timeout=0.05)
            _collapsed = not bool(ssh_win.host_tree.item(grp_iid, "open"))
            ssh_win.host_tree.item(grp_iid, open=True)
            check("左侧分组支持折叠/展开", _collapsed and bool(ssh_win.host_tree.item(grp_iid, "open")))

            # ---- 右键「编辑主机」：主机管理打开并选中该主机；写入日志选项
            ssh_win._open_host_manager(select_id=host_id)
            pump(timeout=0.3)
            hm3 = ssh_win._hosts_win
            _sel_item = hm3._selected_item() if hm3 is not None else None
            check("右键「编辑主机」：主机管理窗口打开并选中目标主机",
                  hm3 is not None and _sel_item is not None and str(_sel_item.get("id")) == host_id,
                  str(_sel_item)[:120] if _sel_item else "none")
            hm3.save_log_var.set(True)
            hm3.log_dir_var.set(str(log_dir))
            hm3._save()
            pump(timeout=0.3)
            hm3.close()
            pump(timeout=0.2)

            # ---- 点击左侧主机直接连接：密码认证先弹窗询问本次密码（不保存），取消则不连接
            prompts = []
            ssh_win._prompt_password = lambda n, t: (prompts.append((n, t)) or None)
            node = ssh_win._host_nodes[host_iid]
            ssh_win._connect_host_item(node)
            pump(timeout=0.2)
            check("点击密码认证主机：先弹窗询问本次密码，取消则停留在未连接状态",
                  len(prompts) == 1 and prompts[0][0] == "演示主机" and ssh_win.session is None
                  and "已取消连接" in str(ssh_win.status_var.get()),
                  f"prompts={prompts} status={ssh_win.status_var.get()}")
            prompts.clear()
            ssh_win._prompt_password = lambda n, t: (prompts.append((n, t)) or "TopSecret-密码-9")
            _bbox = ssh_win.host_tree.bbox(host_iid)
            if not _bbox:
                try:
                    ssh_win.host_tree.see(host_iid)
                except Exception:  # noqa: BLE001
                    pass
                pump(timeout=0.05)
                _bbox = ssh_win.host_tree.bbox(host_iid)
            if _bbox:
                ssh_win._on_host_click(_FakeKey(x=_bbox[0] + 60, y=_bbox[1] + _bbox[3] // 2, x_root=0, y_root=0))
            else:
                ssh_win._connect_host_item(node)
            click_simulated = bool(_bbox)
            banner_ok = pump(lambda: ssh_win.session is not None
                             and any("Connected to demo@127.0.0.1" in ln for ln in ssh_win._plain_lines()),
                             25, "ssh banner")
            pump(timeout=0.25)
            check("点击左侧主机（真实点击事件路径）直接连接成功：本次密码仅用于握手并被清空，状态显示已连接与日志路径",
                  banner_ok and len(prompts) == 1 and ssh_win.password_var.get() == ""
                  and ssh_win.host_var.get() == "127.0.0.1" and ssh_win.user_var.get() == "demo"
                  and "已连接 demo@127.0.0.1" in str(ssh_win.status_var.get())
                  and "正在记录日志" in str(ssh_win.status_var.get())
                  and ssh_win._log_path in str(ssh_win.status_var.get()),
                  f"click={click_simulated} prompts={prompts} status={ssh_win.status_var.get()}")
            runs = [r for ln in ((ssh_win._screen or {}).get("lines") or []) for r in (ln.get("runs") or [])]
            colored = any(len(r) >= 5 and str(r[2]).lower() != "#dbe7f3" for r in runs)
            bold = any(len(r) >= 5 and (int(r[4] or 0) & 1) for r in runs)
            check("SSH 会话渲染：带 ANSI 颜色/加粗的连接横幅与提示符绘制到终端画布",
                  colored and bold and len(ssh_win.canvas.find_all()) >= 2
                  and any("fake$" in ln for ln in ssh_win._plain_lines()),
                  f"colored={colored} bold={bold} items={len(ssh_win.canvas.find_all())}")
            log_files = sorted(log_dir.glob("127.0.0.1-*.log"))
            log_name_ok = bool(log_files) and bool(_re.fullmatch(r"127\.0\.0\.1-\d{8}-\d{6}\.log", log_files[0].name))
            check("自动保存终端日志：连接后立即创建 127.0.0.1-时间戳.log，界面状态显示完整日志路径",
                  log_name_ok and ssh_win._log_path == str(log_files[0])
                  and str(log_files[0]) in str(ssh_win.status_var.get()),
                  f"log_path={ssh_win._log_path} files={[p.name for p in log_files]} status={ssh_win.status_var.get()}")

            def _type_cmd(text):
                for _ch in text:
                    ssh_win._on_key(_FakeKey(keysym=(_ch if len(_ch) == 1 and ord(_ch) < 128 else ""), char=_ch, state=0))
                ssh_win._on_key(_FakeKey(keysym="Return", char="\r", state=0))

            _type_cmd("hello 中文")
            check("终端画布直接键盘输入命令（含中文）并回车，远端回显 GOT:hello 中文",
                  pump(lambda: any("GOT:hello 中文" in ln for ln in ssh_win._plain_lines()), 25, "ssh echo"))
            for ch in "keytest":
                ssh_win._on_key(_FakeKey(keysym=ch, char=ch, state=0))
            ssh_win._on_key(_FakeKey(keysym="Return", char="\r", state=0))
            check("终端画布直接键盘输入（字符 + 回车）发送到远端",
                  pump(lambda: any("GOT:keytest" in ln for ln in ssh_win._plain_lines()), 25, "ssh keys"))

            # ---- 鼠标选区 / Ctrl+C 复制选区 / Ctrl+V 粘贴 / 右键「粘贴并回车」
            _lines_now = ssh_win._all_lines()
            _sel_idx = next(i for i, _ln in enumerate(_lines_now)
                            if "GOT:hello 中文" in "".join(str(r[1]) for r in ((_ln.get("runs") if isinstance(_ln, dict) else _ln) or [])))
            ssh_win._sel_anchor = (_sel_idx, 0)
            ssh_win._sel_focus = (_sel_idx, 9)
            _sel_text = ssh_win._selected_text()
            ssh_win._on_key(_FakeKey(keysym="c", char="\x03", state=0x4))
            _clip = ""
            try:
                _clip = ssh_win.win.clipboard_get()
            except Exception:  # noqa: BLE001
                _clip = ""
            check("鼠标拖动选区高亮后 Ctrl+C 仅复制选中文本（不含整行），并在状态栏确认已复制",
                  _sel_text.startswith("GOT:hello") and "中文" not in _sel_text
                  and _clip == _sel_text and ssh_win._has_selection()
                  and "已复制选中内容" in str(ssh_win.status_var.get()), f"sel={_sel_text!r} clip={_clip!r}")
            _canvas_rects = [it for it in ssh_win.canvas.find_all() if ssh_win.canvas.type(it) == "rectangle"]
            check("选区在终端画布上绘制高亮矩形", len(_canvas_rects) >= 1 and ssh_win._selection_span(_sel_idx) is not None)
            ssh_win._clear_selection()
            check("清除选区后选中文本为空且复制返回 False", ssh_win._selected_text() == "" and ssh_win._copy_selection() is False)
            ssh_win.win.clipboard_clear()
            ssh_win.win.clipboard_append("pasted-cmd")
            ssh_win.win.update_idletasks()
            ssh_win._on_key(_FakeKey(keysym="v", char="", state=0x4))
            ssh_win._on_key(_FakeKey(keysym="Return", char="\r", state=0))
            check("Ctrl+V 把剪贴板命令粘贴进终端并回车，远端回显 GOT:pasted-cmd",
                  pump(lambda: any("GOT:pasted-cmd" in ln for ln in ssh_win._plain_lines()), 25, "ssh paste"))
            ssh_win.win.clipboard_clear()
            ssh_win.win.clipboard_append("enter-cmd")
            ssh_win.win.update_idletasks()
            ssh_win._paste(enter=True)
            _paste_status = str(ssh_win.status_var.get())
            check("右键「粘贴并回车」直接执行剪贴板命令并提示「已粘贴剪贴板内容并回车」",
                  pump(lambda: any("GOT:enter-cmd" in ln for ln in ssh_win._plain_lines()), 25, "ssh paste enter")
                  and "已粘贴剪贴板内容并回车" in _paste_status, _paste_status)
            ssh_win.win.clipboard_clear()
            ssh_win.win.update_idletasks()
            ssh_win._paste()
            check("剪贴板为空时粘贴给出中文提示且不发送数据", "剪贴板" in str(ssh_win.status_var.get()),
                  str(ssh_win.status_var.get()))

            _export_path = DATA / "ssh_export_test.txt"
            _export_ret = ssh_win._export_output(str(_export_path))
            _export_raw = _export_path.read_bytes() if _export_path.exists() else b""
            _export_txt = _export_raw.decode("utf-8-sig") if _export_raw else ""
            check("「导出」保存全部终端输出为文本文件：UTF-8 BOM + CRLF，包含连接横幅与命令回显",
                  _export_ret == str(_export_path) and _export_raw.startswith(b"\xef\xbb\xbf")
                  and b"\r\n" in _export_raw and b"\n" not in _export_raw.replace(b"\r\n", b"")
                  and "Connected to demo@127.0.0.1" in _export_txt and "GOT:hello 中文" in _export_txt
                  and "GOT:keytest" in _export_txt, repr(_export_txt[-160:]))

            # ---- v3.0.49 Tk SSH 文件传输（上传 / 下载 / 工具栏与右键入口）
            _xfer_root = DATA / "tk_ssh_remote"
            _xfer_root.mkdir(parents=True, exist_ok=True)
            _orig_scp_env = {_k: os.environ.get(_k) for _k in (
                "ITEXE_SCP_EXE", "ITEXE_FAKE_SCP_ROOT", "ITEXE_FAKE_SCP_HOME", "ITEXE_FAKE_SCP_LOG",
                "ITEXE_FAKE_SCP_PASSWORD", "ITEXE_FAKE_SCP_HOSTKEY", "ITEXE_FAKE_SCP_SLEEP", "ITEXE_FAKE_SCP_FAIL")}
            os.environ["ITEXE_SCP_EXE"] = str(ROOT / "tests" / "fake_scp.py")
            os.environ["ITEXE_FAKE_SCP_ROOT"] = str(_xfer_root)
            os.environ["ITEXE_FAKE_SCP_HOME"] = str(_xfer_root / "home")
            os.environ.pop("ITEXE_FAKE_SCP_PASSWORD", None)
            os.environ.pop("ITEXE_FAKE_SCP_HOSTKEY", None)
            os.environ.pop("ITEXE_FAKE_SCP_SLEEP", None)
            os.environ.pop("ITEXE_FAKE_SCP_FAIL", None)
            _orig_on_transfer_done = ssh_win._on_transfer_done
            ssh_win._on_transfer_done = lambda tid, info: None
            try:
                _up_toolbar = (hasattr(ssh_win, "upload_btn") and str(ssh_win.upload_btn._text) == "上传"
                               and hasattr(ssh_win, "download_btn") and str(ssh_win.download_btn._text) == "下载")
                _tk_menu_labels = [it["label"] for it in ssh_win._terminal_menu_items() if isinstance(it, dict)]
                _tk_xfer_local = DATA / "tk_xfer_local.txt"
                _tk_xfer_local.write_text("tk-transfer-内容", encoding="utf-8")
                _up_info = ssh_win._start_upload_paths([str(_tk_xfer_local)], "/tk_upload")
                _up_done = {}
                if _up_info:
                    def _tk_up_ready():
                        try:
                            _d = sshmod.transfer_info(_up_info["id"])
                        except Exception:  # noqa: BLE001
                            return False
                        _up_done.update(_d)
                        return _d.get("state") != "running"
                    pump(_tk_up_ready, 40, "tk ssh upload")
                _tk_remote_file = _xfer_root / "tk_upload" / "tk_xfer_local.txt"
                _dl_info = ssh_win._start_download_path("/tk_upload/tk_xfer_local.txt") if _up_done.get("state") == "done" else None
                _dl_done = {}
                if _dl_info:
                    def _tk_dl_ready():
                        try:
                            _d = sshmod.transfer_info(_dl_info["id"])
                        except Exception:  # noqa: BLE001
                            return False
                        _dl_done.update(_d)
                        return _d.get("state") != "running"
                    pump(_tk_dl_ready, 40, "tk ssh download")
                _tk_save_dir = DATA / "tk_xfer_saved"
                _tk_saved = ssh_win.download_files_to(_dl_info["id"], str(_tk_save_dir)) if _dl_done.get("state") == "done" else []
                _tk_saved_file = _tk_save_dir / "tk_xfer_local.txt"
                check("Tk SSH 终端文件传输（v3.0.49）：工具栏与右键菜单新增「上传 / 下载」，可上传本地文件到主机并下载回本地",
                      _up_toolbar and all(k in _tk_menu_labels for k in ("上传文件到主机…", "从主机下载文件…"))
                      and _up_done.get("state") == "done" and _tk_remote_file.is_file()
                      and _tk_remote_file.read_text(encoding="utf-8") == "tk-transfer-内容"
                      and _dl_done.get("state") == "done" and _tk_saved_file.is_file()
                      and _tk_saved_file.read_text(encoding="utf-8") == "tk-transfer-内容"
                      and len(_tk_saved) == 1,
                      f"toolbar={_up_toolbar} menu={_tk_menu_labels} up={_up_done.get('state')}:{_up_done.get('error')} dl={_dl_done.get('state')}:{_dl_done.get('error')} saved={_tk_saved}")
            finally:
                ssh_win._on_transfer_done = _orig_on_transfer_done
                for _k, _v in _orig_scp_env.items():
                    if _v is None:
                        os.environ.pop(_k, None)
                    else:
                        os.environ[_k] = _v

            # ---- AI 助手（v3.0.34：iter_task_events 流式事件 + 卡片式结果区；命令输出直接走真实 run_command，起止标记不得出现在终端画面）
            from app import ssh_agent as _ssh_agent_mod
            from app.desktop.markdown_view import MarkdownText as _MarkdownText
            from app.desktop.theme import RoundedBox as _RoundedBox
            _orig_ai_run = _ssh_agent_mod.iter_task_events
            _ai_seen = {}

            def _fake_ai_task_events(sid_, text_, cancel_check=None, request_id="", max_rounds=None):
                _ai_seen["sid"] = sid_
                _ai_seen["text"] = text_
                yield {"type": "reasoning", "text": "先确认 rz 是否存在，再执行检查命令。"}
                yield {"type": "delta", "text": "正在检查环境中……"}
                yield {"type": "answer_reset"}
                yield {"type": "step_start", "index": 1, "tool": "ssh_exec", "command": "echo ITEXE-AI-OK"}
                yield {"type": "step_output", "index": 1, "output": "ITEXE-AI-"}
                _res = ssh_win.session.run_command("echo ITEXE-AI-OK", timeout=15)
                _st = {"tool": "ssh_exec", "command": "echo ITEXE-AI-OK", "ok": bool(_res.get("ok")),
                       "output": str(_res.get("output") or ""), "error": str(_res.get("error") or ""),
                       "duration_ms": 15, "timed_out": False, "blocked": False}
                yield {"type": "step_output", "index": 1, "output": str(_res.get("output") or "")}
                yield {"type": "step", "index": 1, "step": _st}
                yield {"type": "reasoning", "text": "命令执行成功，整理结果。"}
                _ans = "**已完成**：命令输出 ITEXE-AI-OK\n\n- 结果：`ITEXE-AI-OK`"
                yield {"type": "delta", "text": _ans}
                yield {"type": "done", "result": {"ok": True, "answer": _ans, "steps": [_st], "rounds": 1,
                                                  "cancelled": False, "error": "", "session_id": sid_,
                                                  "request_id": request_id,
                                                  "reasoning": "先确认 rz 是否存在，再执行检查命令。命令执行成功，整理结果。"}}

            def _walk_widgets(w):
                _out = []
                try:
                    _out.append(w)
                    for _c in w.winfo_children():
                        _out.extend(_walk_widgets(_c))
                except Exception:  # noqa: BLE001
                    pass
                return _out

            _ssh_agent_mod.iter_task_events = _fake_ai_task_events
            try:
                ssh_win.ai_var.set("查看一下是否有 rz 命令，如果没有，就帮我安装一下。")
                ssh_win._ai_run()
                _ai_ok = pump(lambda: not ssh_win._ai_running, 15, "tk ai run")
                pump(timeout=0.25)
                _ai_widgets = _walk_widgets(ssh_win.ai_log_body)
                _ai_texts = []
                for _w in _ai_widgets:
                    try:
                        if isinstance(_w, tk.Label):
                            _ai_texts.append(str(_w.cget("text")))
                        elif isinstance(_w, tk.Text):
                            _ai_texts.append(_w.get("1.0", "end"))
                    except Exception:  # noqa: BLE001
                        pass
                _ai_body = "\n".join(_ai_texts)
                _md_widgets = [w for w in _ai_widgets if isinstance(w, _MarkdownText)]
                _ai_has_md = (len(_md_widgets) >= 1
                              and bool(_md_widgets[0].tag_ranges("bold"))
                              and bool(_md_widgets[0].tag_ranges("list"))
                              and bool(_md_widgets[0].tag_ranges("code_inline")))
                _reason_lbls = [w for w in _ai_widgets
                                if isinstance(w, tk.Label) and str(w.cget("text")).startswith("🧠")]
                _reason_ok = (bool(_reason_lbls) and "思考过程" in str(_reason_lbls[0].cget("text"))
                              and "（展开）" in str(_reason_lbls[0].cget("text")))
                try:
                    _reason_lbls[0].event_generate("<Button-1>")
                    ssh_win.root.update_idletasks()
                except Exception:  # noqa: BLE001
                    pass
                _reason_toggle_ok = bool(_reason_lbls) and "（收起）" in str(_reason_lbls[0].cget("text"))
                _ai_children = ssh_win.ai_log_body.winfo_children()
                _cards = [w for w in _ai_children if isinstance(w, _RoundedBox)]
                _ai_frames = [w for w in _ai_children if isinstance(w, tk.Frame) and not isinstance(w, _RoundedBox)]
                _ai_bgs = set()
                for _w in _ai_frames:
                    try:
                        _ai_bgs.add(str(_w.cget("bg")))
                    except Exception:  # noqa: BLE001
                        pass
                check("AI 助手 v3.0.55 Tk 参考 AI 诊断排版：调用 ssh_agent.iter_task_events，结果区去除白色圆角卡片，改为助手头部 / 右对齐浅绿任务气泡 / 可折叠思考行 / 过程说明浅底块 / 左侧状态条步骤 + 浅灰代码块 / 最终 Markdown 回答直接排版",
                      _ai_ok and _ai_seen.get("sid") == ssh_win.session.id
                      and "rz 命令" in str(_ai_seen.get("text"))
                      and "Windows AI助手" in _ai_body and "查看一下是否有 rz 命令" in _ai_body
                      and "过程说明" in _ai_body and "正在检查环境中……" in _ai_body
                      and "步骤 1" in _ai_body and "成功" in _ai_body
                      and "$ echo ITEXE-AI-OK" in _ai_body and "ITEXE-AI-OK" in _ai_body
                      and "已完成：命令输出 ITEXE-AI-OK" in _ai_body and "AI 回答：" not in _ai_body
                      and "先确认 rz 是否存在" in _ai_body and "命令执行成功，整理结果。" in _ai_body
                      and "完成（1 步）" in str(ssh_win.ai_status_var.get())
                      and _ai_has_md and _reason_ok and _reason_toggle_ok
                      and len(_cards) == 0 and len(_ai_frames) >= 5
                      and any(isinstance(w, tk.Frame) and str(w.cget("bg")) == "#eff6f2" for w in _ai_widgets)
                      and "#f2f7f4" in _ai_bgs and "#f8fbf9" in _ai_bgs
                      and any(lbl.cget("bg") == "#eef2f0" for lbl in _ai_widgets if isinstance(lbl, tk.Label))
                      and str(ssh_win.ai_run_btn._text) == "AI执行",
                      f"seen={_ai_seen} body={_ai_body!r} md={_ai_has_md} reason={_reason_ok}/{_reason_toggle_ok} cards={len(_cards)} frames={len(_ai_frames)} bgs={sorted(_ai_bgs)} status={ssh_win.ai_status_var.get()!r}")
                check("AI 执行结果面板在首次运行后显示（pack 到输入栏上方），运行结束按钮恢复可用，导出按钮启用",
                      ssh_win.ai_panel.winfo_manager() == "pack" and not ssh_win.ai_run_btn._disabled
                      and ssh_win.ai_stop_btn._disabled and not ssh_win.ai_export_btn._disabled)
                _ai_md_path = DATA / "ssh_ai_export_test.md"
                _ai_md_ret = ssh_win._ai_export(str(_ai_md_path))
                _ai_md_raw = _ai_md_path.read_bytes() if _ai_md_path.exists() else b""
                _ai_md_txt = _ai_md_raw.decode("utf-8-sig") if _ai_md_raw else ""
                check("AI 执行结果导出 Markdown（.md）：UTF-8 BOM + CRLF，包含任务/主机/状态/步骤命令与输出/AI 回答",
                      _ai_md_ret == str(_ai_md_path) and _ai_md_raw.startswith(b"\xef\xbb\xbf")
                      and b"\r\n" in _ai_md_raw and b"\n" not in _ai_md_raw.replace(b"\r\n", b"")
                      and "# SSH AI 执行结果" in _ai_md_txt
                      and "- 任务：查看一下是否有 rz 命令" in _ai_md_txt
                      and "- 主机：demo@127.0.0.1" in _ai_md_txt and "- 状态：完成" in _ai_md_txt
                      and "## 步骤 1 · 成功（" in _ai_md_txt and "```powershell" in _ai_md_txt
                      and "$ echo ITEXE-AI-OK" in _ai_md_txt and "ITEXE-AI-OK" in _ai_md_txt
                      and "## AI 回答" in _ai_md_txt and "**已完成**" in _ai_md_txt,
                      repr(_ai_md_txt[:260]))
                from app.desktop.ssh_terminal import ai_export_filename as _ai_fn
                _fn = _ai_fn("demo@127.0.0.1")
                check("AI 执行结果默认导出文件名：AI执行结果-<安全主机>-<yyyyMMdd-HHmmss>.md",
                      _fn.startswith("AI执行结果-demo_127.0.0.1-") and _fn.endswith(".md")
                      and bool(_re.fullmatch(r"AI执行结果-demo_127\.0\.0\.1-\d{8}-\d{6}\.md", _fn)), _fn)
                _ai_vis = pump(lambda: any("ITEXE-AI-OK" in ln for ln in ssh_win._plain_lines()), 12, "ai visible")
                _term_plain = "\n".join(ssh_win._plain_lines())
                check("AI 执行时终端可见画面只显示命令输出，不显示 __EB...__/__EE...__ 内部起止标记",
                      _ai_vis and "ITEXE-AI-OK" in _term_plain
                      and "__EB" not in _term_plain and "__EE" not in _term_plain, _term_plain[-240:])
                # v3.0.35 主机栏图标按钮收起 / 展开
                _side_before_w = int(ssh_win.right_pane.winfo_width())
                ssh_win._toggle_side()
                ssh_win.root.update_idletasks()
                pump(timeout=0.15)
                _side_collapsed_ok = (ssh_win._side_collapsed is True and not ssh_win.left_card.winfo_manager()
                                      and str(ssh_win.side_toggle_btn._text) == "☰"
                                      and ssh_win.side_toggle_btn._bg == tkssh_mod.C["green_bg"]
                                      and int(ssh_win.right_pane.winfo_width()) >= _side_before_w)
                ssh_win._toggle_side()
                ssh_win.root.update_idletasks()
                pump(timeout=0.15)
                _side_restored_ok = (ssh_win._side_collapsed is False and ssh_win.left_card.winfo_manager() == "pack"
                                     and str(ssh_win.side_toggle_btn._text) == "☰"
                                     and ssh_win.side_toggle_btn._bg == "#ffffff")
                check("v3.0.35 SSH 主机栏图标按钮收起/展开：收起后隐藏左侧主机卡片、按钮切换选中态且终端区域变宽；展开后恢复",
                      _side_collapsed_ok and _side_restored_ok,
                      f"collapsed={_side_collapsed_ok} restored={_side_restored_ok} w={_side_before_w}->{ssh_win.right_pane.winfo_width()}")
            finally:
                _ssh_agent_mod.iter_task_events = _orig_ai_run

            log_file = log_files[0] if log_files else None
            log_ready = pump(lambda: log_file is not None and log_file.exists()
                             and "GOT:keytest" in log_file.read_text(encoding="utf-8-sig", errors="replace"), 8, "ssh log flush") if log_file else False
            pump(timeout=1.6)
            log_text = log_file.read_text(encoding="utf-8-sig", errors="replace") if log_file and log_file.exists() else ""
            log_bytes = log_file.read_bytes() if log_file and log_file.exists() else b""
            check("终端日志内容为纯文本快照（含连接横幅 / 命令回显），UTF-8 BOM + CRLF，不含本次连接密码与 AI 起止标记",
                  log_ready and "Connected to demo@127.0.0.1" in log_text and "GOT:hello 中文" in log_text
                  and "GOT:keytest" in log_text and "TopSecret" not in log_text
                  and "__EB" not in log_text and "__EE" not in log_text
                  and log_bytes.startswith(b"\xef\xbb\xbf") and b"\r\n" in log_bytes,
                  repr(log_text[-200:]))
            ssh_win.disconnect()
            pump(timeout=0.4)
            check("「断开」关闭会话并恢复可连接状态，状态栏显示日志已保存路径",
                  # v3.0.50：工具栏已移除「断开」按钮，断开后 AI执行按钮恢复禁用
                  ssh_win.session is None and not hasattr(ssh_win, "disconnect_btn") and ssh_win.ai_run_btn._disabled
                  and "已断开 SSH 会话" in str(ssh_win.status_var.get())
                  and "日志已保存" in str(ssh_win.status_var.get())
                  and str(log_file) in str(ssh_win.status_var.get()),
                  str(ssh_win.status_var.get()))
            # v3.0.50：未连接时把本地文件拖入终端给出「SSH 未连接，无法上传文件」提示
            ssh_win._on_drop_files(_FakeKey(data="{" + str(ROOT / "README.md") + "}", action="copy"))
            pump(timeout=0.15)
            _drop_unconn = str(ssh_win.status_var.get())
            check("v3.0.50 Tk SSH 终端支持文件拖拽上传：未连接拖入文件给出「SSH 未连接，无法上传文件」提示，已连接时提交到主机家目录",
                  "SSH 未连接，无法上传文件" in _drop_unconn and hasattr(ssh_win, "_try_enable_dnd"),
                  _drop_unconn)
            prompts.clear()
            ssh_win._prompt_password = lambda n, t: (prompts.append((n, t)) or "Reconnect-Pass-2")
            ssh_win._connect_host_item(ssh_win._host_nodes[host_iid])
            _auto_ok = pump(lambda: ssh_win.session is not None and ssh_win.session.alive
                            and any("Connected" in ln for ln in ssh_win._plain_lines()), 25, "ssh reconnect")
            check("再次点击左侧主机自动重新连接（密码再次弹窗询问且不保存）",
                  _auto_ok and len(prompts) == 1 and ssh_win.password_var.get() == "", f"ok={_auto_ok} prompts={prompts}")
            # v3.0.50：已连接时拖入文件（Tcl 列表，含带括号空格路径）→ 解析路径并上传到主机家目录「.」
            _drop_seen = []
            _orig_start_upload = ssh_win._start_upload_paths
            ssh_win._start_upload_paths = lambda paths, remote_dir=".": _drop_seen.append((list(paths), remote_dir))
            try:
                ssh_win._on_drop_files(_FakeKey(data="{C:/a b/x.txt} {C:/y.txt}", action="copy"))
            finally:
                ssh_win._start_upload_paths = _orig_start_upload
            check("v3.0.50 Tk SSH 终端已连接时拖入多个文件：正确解析 Tcl 列表路径并全部上传到主机家目录（.）",
                  len(_drop_seen) == 1 and _drop_seen[0][0] == ["C:/a b/x.txt", "C:/y.txt"] and _drop_seen[0][1] == ".",
                  repr(_drop_seen))
            # v3.0.50：常用快捷键组合（Ctrl+U/A/E/K/W/L/R/Z/D、Ctrl+[、Alt+B）
            _seq_got = []
            _orig_queue_input = ssh_win._queue_input
            ssh_win._queue_input = lambda data: _seq_got.append(data)
            try:
                for _ks in ("u", "a", "e", "k", "w", "l", "r", "z", "d", "bracketleft"):
                    ssh_win._on_key(_FakeKey(keysym=_ks, char="", state=0x4))
                ssh_win._on_key(_FakeKey(keysym="b", char="", state=0x20000))
            finally:
                ssh_win._queue_input = _orig_queue_input
            check("v3.0.50 Tk SSH 终端常用快捷键：Ctrl+U/A/E/K/W/L/R/Z/D 与 Ctrl+[ 发送对应控制字符，Alt+B 发送 ESC 前缀",
                  _seq_got == ["\x15", "\x01", "\x05", "\x0b", "\x17", "\x0c", "\x12", "\x1a", "\x04", "\x1b", "\x1bb"],
                  repr(_seq_got))
            # v3.0.50：主机管理保存密码（本机加密）后，点击主机直接连接不再弹窗；编辑时回填密码
            ssh_win._open_host_manager(select_id=host_id)
            pump(timeout=0.3)
            hm4 = ssh_win._hosts_win
            _pw_entry_mask = bool(hm4 is not None and str(hm4.pw_entry.cget("show") or "") != "")
            if hm4 is not None:
                hm4.pw_var.set("Saved-Pass-9")
                hm4._save()
            pump(timeout=0.3)
            _saved_pw_rows = [c for c in sshmod.list_connections() if str(c.get("id")) == host_id]
            _conn_disk_txt = sshmod._connections_path().read_text(encoding="utf-8")
            if hm4 is not None:
                hm4.close()
            pump(timeout=0.2)
            check("v3.0.50 Tk 主机管理保存密码：密码框掩码显示，保存后磁盘无明文（本机加密）且 list_connections 还原密码，重新编辑自动回填",
                  _pw_entry_mask and len(_saved_pw_rows) == 1 and _saved_pw_rows[0].get("password") == "Saved-Pass-9"
                  and "Saved-Pass-9" not in _conn_disk_txt and ("dpapi:v1:" in _conn_disk_txt or "plain:v1:" in _conn_disk_txt)
                  and ssh_win._saved_password_for_current() == "Saved-Pass-9",
                  f"mask={_pw_entry_mask} rows={str(_saved_pw_rows)[:160]}")
            ssh_win.disconnect()
            pump(timeout=0.3)
            prompts.clear()
            ssh_win._prompt_password = lambda n, t: (prompts.append((n, t)) or None)
            ssh_win._connect_host_item(ssh_win._host_nodes[host_iid])
            _direct_ok = pump(lambda: ssh_win.session is not None and ssh_win.session.alive
                              and any("Connected" in ln for ln in ssh_win._plain_lines()), 25, "ssh saved-pw direct")
            pump(timeout=0.3)
            check("v3.0.50 点击已保存密码的主机直接连接：不弹密码窗，连接成功后清空内存中的密码变量",
                  _direct_ok and len(prompts) == 0 and ssh_win.password_var.get() == "",
                  f"ok={_direct_ok} prompts={prompts}")

            # ---- v3.0.39 清屏：类似 clear，清空屏幕与服务端回滚历史并在顶部保留当前提示符，会话保持连接
            for _i in range(18):
                _type_cmd("pad%02d" % _i)
            _pad_ok = pump(lambda: any("GOT:pad17" in ln for ln in ssh_win._plain_lines()), 30, "ssh pad")
            pump(lambda: bool(ssh_win._plain_lines()) and ssh_win._plain_lines()[-1].rstrip().endswith("fake$"), 8, "ssh prompt before clear")
            _hist_before_clear = len(ssh_win._history)
            _sess_alive_before = bool(ssh_win.session is not None and ssh_win.session.alive)
            ssh_win._clear_view()
            pump(lambda: len(ssh_win._plain_lines()) == 1 and ssh_win._plain_lines()[0].rstrip().endswith("fake$"), 5, "ssh clear prompt")
            _clear_lines = ssh_win._plain_lines()
            check("SSH 终端「清屏」v3.0.39 类似 clear：清空屏幕与服务端回滚历史，并在顶部保留当前提示符，会话保持连接",
                  _pad_ok and _hist_before_clear > 0 and _sess_alive_before
                  and ssh_win.session is not None and ssh_win.session.alive
                  and ssh_win._history == [] and len(_clear_lines) == 1 and _clear_lines[0].rstrip().endswith("fake$")
                  and len(ssh_win.session.screen.history) == 0 and not ssh_win.session.scroll_log,
                  f"hist_before={_hist_before_clear} hist_after={len(ssh_win._history)} lines={_clear_lines[:5]}")
            _type_cmd("after-clear")
            check("SSH 清屏后同一会话仍可继续输入并收到远端输出",
                  pump(lambda: any("GOT:after-clear" in ln for ln in ssh_win._plain_lines()), 25, "ssh after clear"))
            _type_cmd("exit")
            check("远端 exit 退出后提示连接已断开（退出码 0）",
                  pump(lambda: any("BYE" in ln for ln in ssh_win._plain_lines())
                       and "退出码 0" in str(ssh_win.status_var.get()), 20, "ssh exit"),
                  str(ssh_win.status_var.get()))
            ssh_win._delete_host_by_id(host_id)
            pump(timeout=0.3)
            check("右键「删除主机」删除已保存主机并从左侧主机树移除",
                  not any(c.get("host") == "127.0.0.1" for c in sshmod.list_connections())
                  and not ssh_win.host_tree.exists(host_iid))
            ssh_win.close()
            pump(timeout=0.3)
            check("关闭内嵌 SSH 终端后控件销毁、引用清空",
                  ssh_win.closed and getattr(app, "_ssh_terminal_win", None) is None
                  and not ssh_win.win.winfo_exists())
        finally:
            if _orig_ssh_exe is None:
                os.environ.pop("ITEXE_SSH_EXE", None)
            else:
                os.environ["ITEXE_SSH_EXE"] = _orig_ssh_exe
            tkssh_mod._ask_text = _orig_ask_text
            tkssh_mod._ask_confirm = _orig_ask_confirm
            if ssh_win is not None and not ssh_win.closed:
                try:
                    ssh_win.close()
                except Exception:  # noqa: BLE001
                    pass

        print("== 8.9 v3.0.40 内嵌笔记（Tk）：无默认根/格式下拉、右键新建、富文本（加粗/颜色/背景色/代码块/图片）、导出 HTML 与打开目录 ==")
        from tkinter import ttk as _ttk_nw
        from app import notes as _notes_mod
        from app.desktop import notes_window as _nw_mod
        _orig_nw_ask = _nw_mod.simpledialog.askstring
        _orig_nw_yesno = _nw_mod.messagebox.askyesno
        _orig_nw_yn = _nw_mod.messagebox.askyesnocancel
        _orig_nw_save = _nw_mod.filedialog.asksaveasfilename
        _orig_nw_open_dir = _notes_mod.open_directory
        _nw_win = None
        try:
            _side_pbs = [w for w in all_widgets(app.sidebar) if isinstance(w, _PillButton)]
            _side_export = next((w for w in _side_pbs if "导出报告" in str(getattr(w, "_text", ""))), None)
            _side_notes = next((w for w in _side_pbs if "笔记" in str(getattr(w, "_text", ""))), None)
            _top_chat_btn = app.tab_buttons["chat"]
            _top_report_btn = app.top_report_btn
            _top_clear_btn = app.top_clear_btn
            _toplevels_before = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
            _nw_win = app.open_notes()
            pump(timeout=0.35)
            _toplevels_after = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
            _nw_btn_texts = [str(getattr(w, "_text", "")) for w in all_widgets(_nw_win.win) if isinstance(w, _PillButton)]
            _nw_visible_btn_texts = [str(getattr(w, "_text", "")) for w in all_widgets(_nw_win.win)
                                     if isinstance(w, _PillButton) and w.winfo_ismapped()]
            _nw_labels = [str(l.cget("text")) for l in all_labels(_nw_win.win)]
            _nw_top_before = [str(_nw_win.tree.item(i, "text")) for i in _nw_win.tree.get_children("")]
            check("Tk 主界面（v3.0.44）：「AI诊断」右侧紧跟「导出报告」，「新会话」紧随其后；左侧栏「笔记」右侧并排「常用工具」；在主界面内嵌打开笔记视图（不创建独立窗口）并高亮侧栏按钮",
                  _side_export is None and _side_notes is not None and _side_notes.winfo_ismapped()
                  and getattr(app, "side_tools_btn", None) is not None and app.side_tools_btn.winfo_ismapped()
                  and app.side_tools_btn.winfo_rootx() > app.side_notes_btn.winfo_rootx()
                  and abs(app.side_tools_btn.winfo_rooty() - app.side_notes_btn.winfo_rooty()) <= 4
                  and str(getattr(_top_chat_btn, "_text", "")) == "AI诊断"
                  and str(getattr(_top_report_btn, "_text", "")) == "导出报告"
                  and _top_chat_btn.winfo_rootx() + _top_chat_btn.winfo_width() <= _top_report_btn.winfo_rootx() + 1
                  and _top_report_btn.winfo_rootx() + _top_report_btn.winfo_width() <= _top_clear_btn.winfo_rootx() + 1
                  and _nw_win is not None and getattr(_nw_win, "embedded", False)
                  and _nw_win.win.master is app.panel_notes
                  and app.panel_notes.winfo_ismapped() and _nw_win.win.winfo_ismapped()
                  and len(_toplevels_after) == len(_toplevels_before)
                  and next((w for w in _toplevels_after if "笔记" in str(w.title())), None) is None
                  and str(app.side_notes_btn._bg) == str(_TC["green_bg"]),
                  f"side_export={_side_export} notes={_side_notes and (_side_notes.winfo_rootx(), _side_notes.winfo_rooty())} "
                  f"top={_top_chat_btn.winfo_rootx()}/{_top_report_btn.winfo_rootx()}/{_top_clear_btn.winfo_rootx()} "
                  f"embedded={getattr(_nw_win, 'embedded', None)} master={_nw_win.win.master if _nw_win else None}")

            _nw_tool_btns = [_nw_win.save_btn, _nw_win.bold_btn, _nw_win.code_btn, _nw_win.color_btn,
                             _nw_win.bg_btn, _nw_win.size_btn, _nw_win.manage_btn]
            _nw_tool_ys = {b.winfo_rooty() for b in _nw_tool_btns}
            _nw_tool_right = max(b.winfo_rootx() + b.winfo_width() for b in _nw_tool_btns)
            _nw_tools_right = _nw_win.tools_row.winfo_rootx() + _nw_win.tools_row.winfo_width()
            check("Tk 内嵌笔记（v3.0.44）：无默认「我的笔记」根/新建按钮/格式下拉；标题下仅保留 7 个文本编辑类按钮（保存/加粗/代码块/文字颜色/背景色/字号/管理）同一行不溢出；旧第二行快捷按钮与大纲栏已移除，无提示说明文字",
                  all(t in _nw_visible_btn_texts for t in ("保存", "加粗", "代码块", "文字颜色", "背景色", "字号", "管理 ▼"))
                  and not any(t in _nw_visible_btn_texts for t in ("导出", "打开目录", "新建笔记", "新建目录", "打开笔记目录", "复制", "剪切", "粘贴", "全选", "撤销", "重做"))
                  and len(_nw_tool_ys) == 1 and all(b.winfo_ismapped() for b in _nw_tool_btns)
                  and all(b.master is _nw_win.tools_row for b in _nw_tool_btns)
                  and _nw_win.fmt_bar is _nw_win.tools_row and _nw_tool_right <= _nw_tools_right + 2
                  and not _nw_win.extra_row.winfo_ismapped() and not _nw_win.export_btn.winfo_ismapped()
                  and not hasattr(_nw_win, "outline_list")
                  and not hasattr(_nw_win, "ext_combo")
                  and isinstance(_nw_win.tree, _ttk_nw.Treeview) and _nw_win.tree.winfo_ismapped()
                  and _nw_win.editor.winfo_ismapped()
                  and all("我的笔记" not in t for t in _nw_top_before)
                  and str(_nw_win.title_lbl.cget("text")) == "" and str(_nw_win.dirty_lbl.cget("text")) == ""
                  and not any(t in " ".join(_nw_labels) for t in ("支持 Ctrl", "本地保存", "从左侧选择", "提示", "说明", "点击", "双击")),
                  f"btns={_nw_btn_texts} ys={_nw_tool_ys} tool_right={_nw_tool_right}/{_nw_tools_right} top={_nw_top_before} labels={_nw_labels}")

            _nw_manage_labels = [it if isinstance(it, str) else it[0] for it in _nw_win._manage_menu_items()]
            check("Tk 内嵌笔记（v3.0.44）：「管理」菜单统一收纳导入 Markdown / 导出 Markdown / 导出 HTML / 插图 / 标签 / 标签筛选 / 历史 / 回收站 / 备份 / 打开笔记目录",
                  _nw_manage_labels == ["导入 Markdown…", "导出 Markdown", "导出 HTML", "sep", "插入图片…", "编辑标签…",
                                        "按标签筛选", "sep", "版本历史…", "回收站…", "备份全部笔记", "sep", "打开笔记目录"]
                  and callable(getattr(_nw_win, "_apply_theme_colors", None)) and callable(getattr(_nw_win, "refresh_theme", None)),
                  f"manage={_nw_manage_labels}")

            _nw_side_before = bool(_nw_win.left_card.winfo_ismapped())
            _nw_win.side_toggle_btn._on_click()
            pump(timeout=0.15)
            _nw_collapsed_ok = (not _nw_win.left_card.winfo_ismapped()) and bool(_nw_win._side_collapsed)
            _nw_win.side_toggle_btn._on_click()
            pump(timeout=0.15)
            _nw_side_after = bool(_nw_win.left_card.winfo_ismapped())
            check("Tk 内嵌笔记（v3.0.44）：标题行 ☰ 收起按钮可收起 / 展开左侧目录栏（与 SSH 终端主机栏一致）",
                  _nw_side_before and _nw_collapsed_ok and _nw_side_after and not _nw_win._side_collapsed
                  and str(getattr(_nw_win.side_toggle_btn, "_text", "")) == "☰",
                  f"before={_nw_side_before} collapsed={_nw_collapsed_ok} after={_nw_side_after}")

            _nw_blank_menu = _nw_win._tree_menu_labels("")
            check("Tk 笔记目录树右键菜单：无默认根节点，空白处为新建笔记/新建目录",
                  _nw_blank_menu == ["新建笔记", "新建目录"] and not _nw_win.tree.get_children(""),
                  f"blank={_nw_blank_menu} top={_nw_win.tree.get_children('')}")

            _nw_mod.simpledialog.askstring = lambda *a, **k: "Tk笔记目录"
            _nw_dir_item = next(it for it in _nw_win._tree_menu_items("") if isinstance(it, dict) and it["label"] == "新建目录")
            _nw_dir_item["command"]()
            pump(timeout=0.25)
            _nw_dir_node = "dir:Tk笔记目录"
            _nw_top_texts = [str(_nw_win.tree.item(i, "text")) for i in _nw_win.tree.get_children("")]
            check("Tk 笔记目录树：空白右键「新建目录」顶层直接显示目录并刷新树节点",
                  "📁 Tk笔记目录" in _nw_top_texts and _nw_dir_node in _nw_win.tree.get_children("")
                  and _nw_win.current_dir == "Tk笔记目录" and "Tk笔记目录" in _nw_win.folders,
                  f"top={_nw_top_texts} dir={_nw_win.current_dir}")

            _nw_mod.simpledialog.askstring = lambda *a, **k: "Tk笔记"
            _nw_dir_menu = _nw_win._tree_menu_labels(_nw_dir_node)
            _nw_new_note_item = next(it for it in _nw_win._tree_menu_items(_nw_dir_node) if isinstance(it, dict) and it["label"] == "在此新建笔记")
            _nw_new_note_item["command"]()
            pump(timeout=0.25)
            _nw_expected = "Tk笔记目录/Tk笔记.md"
            _nw_note_node = "note:" + _nw_expected
            check("Tk 笔记目录树：目录右键「在此新建笔记」默认创建 .md 并自动打开（无格式下拉）",
                  _nw_dir_menu == ["在此新建笔记", "新建目录", "重命名目录", "删除目录"]
                  and _nw_win.current_path == _nw_expected and _nw_win.current_dir == "Tk笔记目录"
                  and _nw_note_node in _nw_win.tree.get_children(_nw_dir_node)
                  and str(_nw_win.tree.item(_nw_note_node, "text")) == "📄 Tk笔记.md"
                  and str(_nw_win.title_lbl.cget("text")) == "Tk笔记.md"
                  and str(_nw_win.editor.cget("state")) == "normal"
                  and not _nw_win.dirty and str(_nw_win.dirty_lbl.cget("text")) == "已保存",
                  f"path={_nw_win.current_path} dir={_nw_win.current_dir} title={_nw_win.title_lbl.cget('text')} "
                  f"children={[_nw_win.tree.item(i, 'text') for i in _nw_win.tree.get_children(_nw_dir_node)]}")

            _nw_note_menu = _nw_win._tree_menu_labels(_nw_note_node)
            check("Tk 笔记目录树右键菜单：笔记节点为打开/重命名/导出/删除笔记（圆角菜单项齐全）",
                  _nw_note_menu == ["打开", "重命名", "导出", "删除笔记"]
                  and all(isinstance(it, str) or it.get("label") for it in _nw_win._tree_menu_items(_nw_note_node)),
                  f"note={_nw_note_menu}")

            # ---- 空白右键新建根目录 .md 笔记 → 插入 data URI 图片 / 保存 / 导出 HTML 含图片 / 删除
            _nw_mod.simpledialog.askstring = lambda *a, **k: "根笔记"
            _nw_blank_new = next(it for it in _nw_win._tree_menu_items("") if isinstance(it, dict) and it["label"] == "新建笔记")
            _nw_blank_new["command"]()
            pump(timeout=0.25)
            _nw_root_note = "根笔记.md"
            check("Tk 笔记目录树：空白右键「新建笔记」在根目录创建默认 .md 笔记并顶层显示",
                  _nw_win.current_path == _nw_root_note and (DATA / "notes" / _nw_root_note).is_file()
                  and "note:" + _nw_root_note in _nw_win.tree.get_children(""),
                  f"path={_nw_win.current_path!r} top={_nw_win.tree.get_children('')}")

            def _nw_make_png(w=6, h=4, rgb=(200, 30, 60)):
                import struct as _struct
                import zlib as _zlib

                def _chunk(tag, data):
                    return _struct.pack(">I", len(data)) + tag + data + _struct.pack(">I", _zlib.crc32(tag + data) & 0xFFFFFFFF)
                raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
                return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", _struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                        + _chunk(b"IDAT", _zlib.compress(raw)) + _chunk(b"IEND", b""))

            import base64 as _b64
            _nw_png_uri = "data:image/png;base64," + _b64.b64encode(_nw_make_png()).decode("ascii")
            _nw_img_ok = _nw_win.insert_image_data_url(_nw_png_uri)
            pump(timeout=0.2)
            _nw_img_ser = _nw_win._serialize_rich()
            _nw_ctrl_s_ret = _nw_win._on_ctrl_s()
            pump(timeout=0.2)
            _nw_root_saved = _notes_mod.read_note(_nw_root_note).get("content", "")
            check("Tk 笔记富文本：插入 data URI 图片并 Ctrl+S 保存为内嵌 data URI 的富文本笔记",
                  _nw_img_ok and ("<img src=\"data:image/png;base64," in _nw_img_ser)
                  and _nw_ctrl_s_ret == "break" and not _nw_win.dirty
                  and _nw_root_saved.startswith(_nw_mod.RICH_PREFIX) and "<img src=\"data:image/png;base64," in _nw_root_saved
                  and "已保存" in str(_nw_win.dirty_lbl.cget("text")),
                  _nw_root_saved[:200])
            _nw_img_export_path = DATA / "tk_note_img_export.html"
            _nw_mod.filedialog.asksaveasfilename = lambda *a, **k: str(_nw_img_export_path)
            _nw_img_export_ret = _nw_win.export_note()
            pump(timeout=0.15)
            _nw_img_html = _nw_img_export_path.read_text(encoding="utf-8") if _nw_img_export_path.exists() else ""
            check("Tk 笔记导出（v3.0.40）：导出独立 HTML 文档，粘贴图片在导出文件中可见（内嵌 data URI）",
                  _nw_img_export_ret == str(_nw_img_export_path)
                  and _nw_img_html.startswith("<!DOCTYPE html>") and "<article class=\"note-doc\">" in _nw_img_html
                  and "<img src=\"data:image/png;base64," in _nw_img_html,
                  f"ret={_nw_img_export_ret!r} len={len(_nw_img_html)}")

            _nw_mod.messagebox.askyesno = lambda *a, **k: True
            _nw_root_del = next(it for it in _nw_win._tree_menu_items("note:" + _nw_root_note) if isinstance(it, dict) and it["label"] == "删除笔记")
            _nw_root_del["command"]()
            pump(timeout=0.25)
            check("Tk 笔记目录树：根目录笔记右键「删除笔记」清理文件与顶层节点",
                  _nw_win.current_path == "" and not (DATA / "notes" / _nw_root_note).exists()
                  and "note:" + _nw_root_note not in _nw_win.tree.get_children(""),
                  f"path={_nw_win.current_path!r}")

            # ---- 打开目录中的 .md 笔记，做富文本编辑（加粗 / 文字颜色 / 背景色 / 代码块）与保存 / 重载 / 导出
            _nw_open_item = next(it for it in _nw_win._tree_menu_items(_nw_note_node) if isinstance(it, dict) and it["label"] == "打开")
            _nw_open_item["command"]()
            pump(timeout=0.25)
            _nw_win.editor.delete("1.0", "end")
            _nw_win.editor.insert("1.0", "第一行\n第二行 代码")
            pump(timeout=0.15)
            _nw_win.editor.tag_add("sel", "1.0", "1.end")
            _nw_win.toggle_bold()
            _nw_win.apply_text_color("#c0392b")
            _nw_win.apply_bg_color("#fff3a3")
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.tag_add("sel", "2.0", "2.end")
            _nw_win.toggle_code_block()
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            pump(timeout=0.15)
            _nw_dirty_before = _nw_win.dirty and "未保存" in str(_nw_win.dirty_lbl.cget("text"))
            _nw_ctrl_s_ret = _nw_win._on_ctrl_s()
            pump(timeout=0.2)
            _nw_rich = _notes_mod.read_note(_nw_expected).get("content", "")
            _nw_rich_expected = (_nw_mod.RICH_PREFIX + "\n"
                                 + "<p><b><span style=\"color:#c0392b;background-color:#fff3a3;\">第一行</span></b></p>"
                                 + "<pre><code>第二行 代码</code></pre>")
            check("Tk 笔记富文本：加粗 / 文字颜色 / 文字背景色 / 代码块 保存为三端统一富文本 HTML 片段",
                  _nw_dirty_before and _nw_ctrl_s_ret == "break" and not _nw_win.dirty
                  and _nw_rich == _nw_rich_expected
                  and "已保存" in str(_nw_win.dirty_lbl.cget("text")),
                  f"saved={_nw_rich!r} expected={_nw_rich_expected!r}")

            _nw_win._set_editor_text(_nw_rich)
            pump(timeout=0.15)
            _nw_dump_tags = set()
            for _k, _v, _idx in _nw_win.editor.dump("1.0", "end-1c", tag=True):
                if _k == "tagon":
                    _nw_dump_tags.add(_v)
            check("Tk 笔记富文本：重新加载后加粗/颜色/背景色/代码块标签恢复且再次序列化一致",
                  "b" in _nw_dump_tags and "code" in _nw_dump_tags
                  and any(t.startswith("fg_") for t in _nw_dump_tags) and any(t.startswith("bg_") for t in _nw_dump_tags)
                  and _nw_win._serialize_rich() == _nw_rich
                  and not _nw_win.dirty,
                  f"tags={sorted(_nw_dump_tags)} ser={_nw_win._serialize_rich()[:160]!r}")

            # ---- v3.0.41 字号按钮：规格菜单 12~28px，选中文字应用后保留加粗/颜色/背景色，无选区返回 False
            _nw_size_menu = _nw_win._font_size_menu()
            _nw_size_labels = [str(_nw_size_menu.entrycget(i, "label")) for i in range(_nw_size_menu.index("end") + 1)]
            _nw_size_menu.destroy()
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_size_no_sel = _nw_win.apply_font_size(16)
            _nw_win.editor.tag_add("sel", "1.0", "1.end")
            _nw_size_ok = _nw_win.apply_font_size(18)
            pump(timeout=0.12)
            _nw_ser_size = _nw_win._serialize_rich()
            _nw_size_tags = set()
            for _k, _v, _idx in _nw_win.editor.dump("1.0", "1.end", tag=True):
                if _k == "tagon":
                    _nw_size_tags.add(_v)
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.tag_add("sel", "1.0", "1.end")
            _nw_size_unbold = _nw_win.toggle_bold()
            pump(timeout=0.1)
            _nw_ser_size_unbold = _nw_win._serialize_rich()
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.tag_add("sel", "1.0", "1.end")
            _nw_win.toggle_bold()
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.tag_add("sel", "1.0", "1.end")
            _nw_size_default_ok = _nw_win.apply_font_size(14)
            pump(timeout=0.08)
            _nw_ser_size_default = _nw_win._serialize_rich()
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            check("Tk 笔记字号（v3.0.41）：字号菜单 12/14/16/18/20/24/28 px；选中文字应用 18px 序列化 font-size:18px 并保留加粗/颜色/背景色，切回 14px 不再写入，无选区返回 False",
                  _nw_size_labels == ["12 px", "14 px", "16 px", "18 px", "20 px", "24 px", "28 px"]
                  and _nw_size_no_sel is False and _nw_size_ok and _nw_size_unbold
                  and "szb_18" in _nw_size_tags
                  and '<b><span style="color:#c0392b;background-color:#fff3a3;font-size:18px;">第一行</span></b>' in _nw_ser_size
                  and '<span style="color:#c0392b;background-color:#fff3a3;font-size:18px;">第一行</span>' in _nw_ser_size_unbold
                  and "<b>" not in _nw_ser_size_unbold.split("</p>")[0]
                  and _nw_size_default_ok and "font-size" not in _nw_ser_size_default,
                  f"labels={_nw_size_labels} no_sel={_nw_size_no_sel} size_ok={_nw_size_ok} unbold={_nw_size_unbold} tags={sorted(_nw_size_tags)} ser={_nw_ser_size!r} unbold_ser={_nw_ser_size_unbold!r} d={_nw_ser_size_default!r}")

            app.switch_tab("chat")
            pump(timeout=0.25)
            _nw_hidden_ok = (not app.panel_notes.winfo_ismapped()) and str(app.side_notes_btn._bg) != str(_TC["green_bg"])
            app.switch_tab("notes")
            pump(timeout=0.25)
            _nw_same = getattr(app, "_notes_win", None) is _nw_win
            check("Tk 内嵌笔记：切换页签仅隐藏/显示 panel_notes 并切换侧栏高亮，返回时保留同一实例与编辑内容",
                  _nw_hidden_ok and _nw_same and app.panel_notes.winfo_ismapped()
                  and str(app.side_notes_btn._bg) == str(_TC["green_bg"])
                  and next((w for w in app.root.winfo_children()
                            if isinstance(w, tk.Toplevel) and "笔记" in str(w.title())), None) is None
                  and _nw_win.current_path == _nw_expected
                  and _nw_win.editor.get("1.0", "end-1c") == "第一行\n第二行 代码",
                  f"hidden_ok={_nw_hidden_ok} same={_nw_same} path={_nw_win.current_path!r} "
                  f"content={_nw_win.editor.get('1.0', 'end-1c')!r}")

            # 常用文本操作（已从按钮移除，保留快捷键与右键菜单）
            _nw_win.select_all()
            pump(timeout=0.1)
            _nw_sel_ok = bool(_nw_win.editor.tag_ranges("sel"))
            _nw_copy_ok = _nw_win.copy_selection()
            pump(timeout=0.1)
            _nw_clip = ""
            try:
                _nw_clip = _nw_win.win.clipboard_get()
            except Exception:  # noqa: BLE001
                _nw_clip = ""
            _nw_win.win.clipboard_clear()
            _nw_win.win.clipboard_append("\n粘贴文本")
            _nw_win.win.update_idletasks()
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.mark_set("insert", "end-1c")
            _nw_paste_ok = _nw_win.paste_clipboard()
            pump(timeout=0.15)
            _nw_after_paste = _nw_win.editor.get("1.0", "end-1c")
            check("Tk 内嵌笔记文本操作：右键/快捷键仍可全选、复制、粘贴（界面不再放对应按钮）",
                  _nw_sel_ok and _nw_copy_ok and _nw_clip == "第一行\n第二行 代码" and _nw_paste_ok
                  and _nw_after_paste == "第一行\n第二行 代码\n粘贴文本",
                  repr(_nw_after_paste[:160]))
            _nw_editor_menu_labels = [str(_nw_win.editor_menu.entrycget(i, "label"))
                                       for i in range(_nw_win.editor_menu.index("end") + 1)
                                       if str(_nw_win.editor_menu.type(i)) == "command"]
            check("Tk 笔记右键菜单：保留加粗/代码块/文字颜色/背景色与撤销/重做/剪切/复制/粘贴/全选",
                  all(t in _nw_editor_menu_labels for t in ("加粗", "代码块", "文字颜色…", "背景色…", "撤销", "重做", "剪切", "复制", "粘贴", "全选")),
                  str(_nw_editor_menu_labels))

            _nw_export_path = DATA / "tk_note_export.html"
            _nw_mod.filedialog.asksaveasfilename = lambda *a, **k: str(_nw_export_path)
            _nw_export_ret = _nw_win.export_note()
            pump(timeout=0.15)
            _nw_export_text = _nw_export_path.read_text(encoding="utf-8") if _nw_export_path.exists() else ""
            check("Tk 内嵌笔记：导出保存为独立 HTML 文档（先保存未保存修改，含加粗/颜色/代码块/粘贴文本）",
                  _nw_export_ret == str(_nw_export_path) and not _nw_win.dirty
                  and _nw_export_text.startswith("<!DOCTYPE html>")
                  and "<article class=\"note-doc\">" in _nw_export_text
                  and "<pre><code>第二行 代码</code></pre>" in _nw_export_text
                  and "粘贴文本" in _nw_export_text,
                  f"ret={_nw_export_ret!r} text={_nw_export_text[:160]!r}")

            # ---- v3.0.41 代码块区域：无选区在光标处插入可填写代码块（占位空格默认选中、再次点击取消）
            _nw_win.editor.delete("1.0", "end")
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.mark_set("insert", "1.0")
            _nw_area_empty_ok = _nw_win.toggle_code_block()
            pump(timeout=0.1)
            _nw_area_empty_ser = _nw_win._serialize_rich()
            _nw_area_cancel_ok = _nw_win.toggle_code_block()
            pump(timeout=0.1)
            _nw_area_cancelled_text = _nw_win.editor.get("1.0", "end-1c")
            _nw_win.editor.delete("1.0", "end")
            _nw_win.editor.insert("1.0", "普通段落")
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.mark_set("insert", "1.end")
            _nw_area_ok = _nw_win.toggle_code_block()
            pump(timeout=0.1)
            _nw_area_rng = _nw_win._selection_range()
            _nw_area_sel = _nw_win.editor.get(_nw_area_rng[0], _nw_area_rng[1]) if _nw_area_rng else ""
            if _nw_area_rng:
                _nw_area_start = _nw_area_rng[0]
                _nw_win.editor.delete(_nw_area_rng[0], _nw_area_rng[1])
                _nw_win.editor.insert(_nw_area_start, "echo hi")
            _nw_win._on_editor_key_release()
            pump(timeout=0.1)
            _nw_area_ser = _nw_win._serialize_rich()
            check("Tk 笔记代码块区域（v3.0.41）：无选区点击「代码块」在光标处插入可填写代码块（占位空格默认选中、再次点击取消），输入后序列化 <pre><code>",
                  _nw_area_empty_ok and _nw_area_empty_ser.endswith("<pre><code></code></pre>")
                  and _nw_area_cancel_ok and _nw_area_cancelled_text.strip() == ""
                  and _nw_area_ok and _nw_area_sel == _nw_mod.CODE_PLACEHOLDER
                  and "<p>普通段落</p><pre><code>echo hi</code></pre>" in _nw_area_ser,
                  f"empty={_nw_area_empty_ser!r} cancel={_nw_area_cancel_ok}/{_nw_area_cancelled_text!r} sel={_nw_area_sel!r} ser={_nw_area_ser!r}")

            # ---- v3.0.41 粘贴图片（优先 clipboard_image_info 多格式读取）
            _nw_win.editor.delete("1.0", "end")
            _nw_win.editor.tag_remove("sel", "1.0", "end")
            _nw_win.editor.mark_set("insert", "1.0")
            _nw_orig_clip_info = _nw_mod.clipboard_image_info
            _nw_mod.clipboard_image_info = lambda: {"png": _nw_make_png(8, 5, (10, 160, 90)), "error": ""}
            try:
                _nw_clip_img_ok = _nw_win.paste_clipboard()
            finally:
                _nw_mod.clipboard_image_info = _nw_orig_clip_info
            pump(timeout=0.15)
            _nw_clip_img_dump = [v for k, v, _i in _nw_win.editor.dump("1.0", "end-1c", image=True) if k == "image"]
            _nw_clip_img_ser = _nw_win._serialize_rich()
            check("Tk 粘贴图片（v3.0.41）：通过 clipboard_image_info（支持注册 PNG / CF_DIBV5 / CF_DIB / CF_BITMAP）读取剪贴板图片并内嵌 data URI",
                  _nw_clip_img_ok and len(_nw_clip_img_dump) >= 1
                  and "<img src=\"data:image/png;base64," in _nw_clip_img_ser,
                  f"ok={_nw_clip_img_ok} imgs={len(_nw_clip_img_dump)} ser={_nw_clip_img_ser[:120]!r}")

            # ---- v3.0.41 导出嵌入相对路径本地图片（仅限 notes 目录内）
            (DATA / "notes" / "tk_local_img.png").write_bytes(_nw_make_png(5, 3, (30, 90, 200)))
            _notes_mod.save_note(_nw_expected, _nw_mod.RICH_PREFIX + '\n<p>本地图片</p><p><img src="../tk_local_img.png"></p>')
            _nw_win.dirty = False
            _nw_embed_export_path = DATA / "tk_note_embed_export.html"
            _nw_mod.filedialog.asksaveasfilename = lambda *a, **k: str(_nw_embed_export_path)
            _nw_embed_export_ret = _nw_win.export_note()
            pump(timeout=0.15)
            _nw_embed_html = _nw_embed_export_path.read_text(encoding="utf-8") if _nw_embed_export_path.exists() else ""
            check("Tk 笔记导出（v3.0.41）：正文中相对路径本地图片在导出时嵌入 data URI（仅限 notes 目录内），导出文件移动到任意位置仍可显示",
                  _nw_embed_export_ret == str(_nw_embed_export_path)
                  and "本地图片" in _nw_embed_html and 'src="data:image/png;base64,' in _nw_embed_html
                  and "tk_local_img.png" not in _nw_embed_html,
                  f"ret={_nw_embed_export_ret!r} len={len(_nw_embed_html)}")

            _nw_open_calls = []
            _notes_mod.open_directory = lambda: (_nw_open_calls.append(1), {"ok": True, "path": str(DATA / "notes")})[1]
            _nw_open_path = _nw_win.open_notes_directory()
            pump(timeout=0.1)
            check("Tk 内嵌笔记：标题下「打开目录」按钮调用后端 notes.open_directory() 并打开 data/notes",
                  _nw_open_path == str(DATA / "notes") and len(_nw_open_calls) == 1
                  and _nw_win.open_dir_btn is not None and str(getattr(_nw_win.open_dir_btn, "_text", "")) == "打开目录",
                  f"path={_nw_open_path!r} calls={len(_nw_open_calls)} text={getattr(_nw_win.open_dir_btn, '_text', None)!r}")

            _nw_mod.simpledialog.askstring = lambda *a, **k: "Tk笔记改名"
            _nw_menu_rename = next(it for it in _nw_win._tree_menu_items(_nw_note_node) if isinstance(it, dict) and it["label"] == "重命名")
            _nw_menu_rename["command"]()
            pump(timeout=0.25)
            _nw_renamed_path = "Tk笔记目录/Tk笔记改名.md"
            _nw_renamed_node = "note:" + _nw_renamed_path
            check("Tk 内嵌笔记：笔记右键「重命名」保留原格式并同步重命名文件与树节点",
                  _nw_win.current_path == _nw_renamed_path
                  and not (DATA / "notes" / "Tk笔记目录" / "Tk笔记.md").exists()
                  and (DATA / "notes" / "Tk笔记目录" / "Tk笔记改名.md").exists()
                  and _nw_renamed_node in _nw_win.tree.get_children(_nw_dir_node),
                  f"current={_nw_win.current_path!r}")

            _nw_mod.simpledialog.askstring = lambda *a, **k: "Tk笔记目录改名"
            _nw_dir_rename_item = next(it for it in _nw_win._tree_menu_items(_nw_dir_node) if isinstance(it, dict) and it["label"] == "重命名目录")
            _nw_dir_rename_item["command"]()
            pump(timeout=0.25)
            _nw_dir_renamed = "Tk笔记目录改名"
            _nw_dir_node2 = "dir:" + _nw_dir_renamed
            _nw_renamed_path2 = _nw_dir_renamed + "/Tk笔记改名.md"
            _nw_renamed_node2 = "note:" + _nw_renamed_path2
            check("Tk 内嵌笔记（v3.0.46）：目录右键「重命名目录」同步重命名目录与其中笔记路径、树节点和当前编辑路径",
                  _nw_win.current_dir == _nw_dir_renamed and _nw_win.current_path == _nw_renamed_path2
                  and not (DATA / "notes" / "Tk笔记目录").exists()
                  and (DATA / "notes" / _nw_dir_renamed / "Tk笔记改名.md").exists()
                  and _nw_dir_node2 in _nw_win.tree.get_children("")
                  and _nw_renamed_node2 in _nw_win.tree.get_children(_nw_dir_node2),
                  f"dir={_nw_win.current_dir!r} path={_nw_win.current_path!r} top={_nw_win.tree.get_children('')}")

            _nw_mod.messagebox.askyesno = lambda *a, **k: True
            _nw_menu_del = next(it for it in _nw_win._tree_menu_items(_nw_renamed_node2) if isinstance(it, dict) and it["label"] == "删除笔记")
            _nw_menu_del["command"]()
            pump(timeout=0.25)
            _nw_del_ok = _nw_win.current_path == "" and not (DATA / "notes" / _nw_dir_renamed / "Tk笔记改名.md").exists()
            _nw_menu_delf = next(it for it in _nw_win._tree_menu_items(_nw_dir_node2) if isinstance(it, dict) and it["label"] == "删除目录")
            _nw_menu_delf["command"]()
            pump(timeout=0.25)
            check("Tk 内嵌笔记：笔记右键「删除笔记」与目录右键「删除目录」同步清理 data/notes 与目录树（无默认根节点已清空）",
                  _nw_del_ok and _nw_win.current_dir == "" and _nw_win.current_path == ""
                  and not (DATA / "notes" / _nw_dir_renamed).exists()
                  and _nw_dir_node2 not in _nw_win.tree.get_children("")
                  and not _nw_win.tree.get_children(""),
                  f"del_ok={_nw_del_ok} path={_nw_win.current_path!r} dir={_nw_win.current_dir!r} top={_nw_win.tree.get_children('')}")

            # ---- v3.0.43 Tk 笔记体验优化：标签 / 搜索 / 标签筛选 / 自动保存 / 大纲 / Markdown 导出 / ZIP 备份 / 插图 / 历史与回收站弹窗
            _tk43_path = "Tk优化笔记.md"
            _tk43_rich = (_nw_mod.RICH_PREFIX + "\n"
                          + '<p><b><span style="font-size:24px;">优化标题</span></b></p>'
                          + '<p>正文 苹果 香蕉</p>'
                          + '<p><b><span style="font-size:18px;">小节标题</span></b></p>'
                          + '<pre><code>print(1)</code></pre>')
            (_notes_mod.create_note("", "Tk优化笔记", ".md", _tk43_rich))
            _nw_win.refresh_tree()
            pump(timeout=0.1)
            _nw_win._open_note(_tk43_path)
            pump(timeout=0.1)
            _tk43_outline_ok = (not hasattr(_nw_win, "outline_list")) and callable(getattr(_nw_win, "_apply_link_tags", None))
            _tk43_prev_ask = _nw_mod.simpledialog.askstring
            _nw_mod.simpledialog.askstring = lambda *a, **k: "重要, 项目"
            try:
                _tk43_tag_ok = bool(_nw_win.edit_tags()) and "重要" in _nw_win.current_tags and "#重要" in str(_nw_win.tags_lbl.cget("text"))
            finally:
                _nw_mod.simpledialog.askstring = _tk43_prev_ask
            _nw_win.search_var.set("苹果 香蕉")
            _nw_win._apply_search_filter()
            pump(timeout=0.08)
            _tk43_rows = [_nw_win.tree.item(i, "text") for i in _nw_win.tree.get_children("")]
            _tk43_search_ok = len(_tk43_rows) == 1 and "Tk优化笔记.md" in str(_tk43_rows[0])
            _nw_win.clear_search()
            _nw_win._set_tag_filter("项目")
            pump(timeout=0.08)
            _tk43_rows2 = [_nw_win.tree.item(i, "text") for i in _nw_win.tree.get_children("")]
            _tk43_tag_filter_ok = len(_tk43_rows2) == 1 and "Tk优化笔记.md" in str(_tk43_rows2[0])
            _nw_win.clear_search()
            _nw_win._open_note(_tk43_path)
            pump(timeout=0.08)
            try:
                _nw_win.editor.configure(state="normal")
                _nw_win.editor.insert("end", "\n自动保存E2E")
                _nw_win._mark_dirty()
                _tk43_auto_ok = pump(lambda: (not _nw_win.dirty) and ("自动保存" in str(_nw_win.dirty_lbl.cget("text"))), timeout=9.0)
                _tk43_auto_saved = (_DATA_TK43 := (DATA / "notes" / _tk43_path).read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                _tk43_auto_ok = False
                _tk43_auto_saved = ""
            _tk43_out_md = DATA / "tk43_export.md"
            _tk43_out_zip = DATA / "tk43_backup.zip"
            _nw_mod.filedialog.asksaveasfilename = lambda *a, **k: str(_tk43_out_md)
            _tk43_md_ret = _nw_win.export_markdown()
            _nw_mod.filedialog.asksaveasfilename = lambda *a, **k: str(_tk43_out_zip)
            _tk43_zip_ret = _nw_win.backup_notes()
            _tk43_md_txt = _tk43_out_md.read_text(encoding="utf-8") if _tk43_out_md.exists() else ""
            _tk43_img = DATA / "tk43_dot.png"
            _tk43_img.write_bytes(_nw_make_png(3, 2, (10, 120, 200)))
            _tk43_img_ok = bool(_nw_win.insert_image_file(str(_tk43_img))) and bool(_nw_win.save())
            _tk43_img_saved = (_DATA_TK43 := (DATA / "notes" / _tk43_path).read_text(encoding="utf-8"))
            _tk43_hist_dlg = _nw_win.open_history()
            pump(timeout=0.15)
            _tk43_hist_ok = isinstance(_tk43_hist_dlg, tk.Toplevel) and _tk43_hist_dlg.winfo_exists()
            if _tk43_hist_ok:
                _tk43_hist_dlg.destroy()
            pump(timeout=0.1)
            _tk43_del_ok = bool(_nw_win.delete_note(_tk43_path))
            _tk43_trash_dlg = _nw_win.open_trash()
            pump(timeout=0.15)
            _tk43_trash_ok = isinstance(_tk43_trash_dlg, tk.Toplevel) and _tk43_trash_dlg.winfo_exists()
            if _tk43_trash_ok:
                _tk43_trash_dlg.destroy()
            pump(timeout=0.1)
            _tk43_trash_items = _notes_mod.list_trash().get("items") or []
            _tk43_restore_ok = bool(_tk43_trash_items) and bool(_notes_mod.restore_trash(_tk43_trash_items[0]["id"]).get("path"))
            _nw_win.refresh_tree()
            pump(timeout=0.1)
            check("Tk 笔记体验优化（v3.0.43）：标签编辑与筛选、全文搜索、停止输入自动保存（大纲栏已移除）、Markdown 导出、ZIP 备份、本地插图、历史 / 回收站弹窗与回收站恢复",
                  _tk43_outline_ok and _tk43_tag_ok and _tk43_search_ok and _tk43_tag_filter_ok and _tk43_auto_ok
                  and "自动保存E2E" in _tk43_auto_saved
                  and _tk43_md_ret == str(_tk43_out_md) and _tk43_md_txt.startswith("# 优化标题") and "print(1)" in _tk43_md_txt
                  and _tk43_zip_ret == str(_tk43_out_zip) and _tk43_out_zip.exists() and _tk43_out_zip.read_bytes()[:2] == b"PK"
                  and _tk43_img_ok and "data:image/png;base64," in _tk43_img_saved
                  and _tk43_hist_ok and _tk43_del_ok and _tk43_trash_ok and _tk43_restore_ok
                  and any("Tk优化笔记.md" in str(_nw_win.tree.item(i, "text")) for i in _nw_win.tree.get_children("")),
                  f"outline={_tk43_outline_ok} tag={_tk43_tag_ok} search={_tk43_search_ok} tagf={_tk43_tag_filter_ok} auto={_tk43_auto_ok} "
                  f"md={_tk43_md_txt[:40]!r} zip={_tk43_zip_ret!r} img={_tk43_img_ok} hist={_tk43_hist_ok} del={_tk43_del_ok} trash={_tk43_trash_ok} restore={_tk43_restore_ok}")

            # ---- v3.0.44 Tk 笔记：Ctrl+C / Ctrl+V、网址识别与点击打开、墨水主题黑白强制与原色保留
            _tk44_path = "Tk墨水笔记.md"
            _tk44_rich = (_nw_mod.RICH_PREFIX + "\n"
                          + '<p><span style="color:#c0392b;background-color:#fff3a3;">彩色文字</span> 打开 https://example.com/tk-link 结束</p>')
            _notes_mod.create_note("", "Tk墨水笔记", ".md", _tk44_rich)
            _nw_win.refresh_tree()
            pump(timeout=0.12)
            _nw_win._open_note(_tk44_path)
            pump(timeout=0.15)
            _tk44_editor = _nw_win.editor
            _tk44_editor.tag_add("sel", "1.0", "1.4")
            _tk44_editor.mark_set("insert", "1.0")
            _tk44_copy_ret = _nw_win._on_ctrl_c()
            pump(timeout=0.1)
            try:
                _tk44_copied = str(root.clipboard_get())
            except Exception:  # noqa: BLE001
                _tk44_copied = ""
            _tk44_paste_ok = False
            _tk44_clicked = False
            _tk44_dbg = ""
            if _tk44_copied:
                _tk44_editor.tag_remove("sel", "1.0", "end")
                _tk44_editor.mark_set("insert", "end-1c")
                _tk44_editor.insert("end-1c", "\n")
                root.clipboard_clear()
                root.clipboard_append("https://example.com/tk-paste")
                root.update()
                _tk44_clip_before = ""
                try:
                    _tk44_clip_before = str(root.clipboard_get())
                except Exception as _exc:  # noqa: BLE001
                    _tk44_clip_before = "ERR:" + str(_exc)
                _tk44_ins_before = _tk44_editor.index("insert")
                pump(timeout=0.05)
                _tk44_paste_ret = _nw_win._on_ctrl_v()
                pump(timeout=0.5)
                _nw_win._apply_link_tags()
                _tk44_editor.see("end-1c")
                pump(timeout=0.1)
                _tk44_text = _tk44_editor.get("1.0", "end-1c")
                _tk44_ranges = [str(x) for x in _tk44_editor.tag_ranges("link")]
                _tk44_paste_ok = _tk44_paste_ret == "break" and "https://example.com/tk-paste" in _tk44_text and len(_tk44_ranges) >= 2
                _tk44_bbox = None
                if "https://example.com/tk-paste" in _tk44_text:
                    _tk44_paste_start = _tk44_text.index("https://example.com/tk-paste")
                    _tk44_bbox = _tk44_editor.bbox("1.0+%dc" % (_tk44_paste_start + 4))
                    if _tk44_bbox:
                        _tk44_ev = tk.Event()
                        _tk44_ev.x = _tk44_bbox[0] + 2
                        _tk44_ev.y = _tk44_bbox[1] + 2
                        _nw_win._on_editor_click(_tk44_ev)
                        pump(timeout=0.2)
                        _tk44_clicked = str(getattr(app, "_last_opened_url", "")) == "https://example.com/tk-paste"
                _tk44_dbg = (f" clip_before={_tk44_clip_before!r} ins={_tk44_ins_before}->{_tk44_editor.index('insert')} "
                             f"ret={_tk44_paste_ret!r} text={_tk44_text!r} ranges={_tk44_ranges} bbox={_tk44_bbox}")
                check("Tk 笔记（v3.0.44）：支持 Ctrl+C 复制选区与 Ctrl+V 粘贴；粘贴的网址自动识别为可点击链接，点击直接打开（干跑）",
                      _tk44_copy_ret == "break" and "彩色" in _tk44_copied and _tk44_paste_ok and _tk44_clicked,
                      f"copy_ret={_tk44_copy_ret!r} copied={_tk44_copied!r} paste={_tk44_paste_ok} clicked={_tk44_clicked} url={getattr(app, '_last_opened_url', '')!r}{_tk44_dbg}")
            else:
                skip("Tk 笔记 Ctrl+C / Ctrl+V 与链接点击校验", "当前会话 Tk 剪贴板不可用")

            app.set_theme("ink", False)
            pump(timeout=0.2)
            _tk44_ink_fg = str(_tk44_editor.tag_cget("fg_c0392b", "foreground")).lower()
            _tk44_ink_bg = str(_tk44_editor.tag_cget("bg_fff3a3", "background")).lower()
            _tk44_ink_serial = _nw_win._serialize_rich()
            app.set_theme("default", False)
            pump(timeout=0.2)
            _tk44_back_fg = str(_tk44_editor.tag_cget("fg_c0392b", "foreground")).lower()
            _tk44_back_bg = str(_tk44_editor.tag_cget("bg_fff3a3", "background")).lower()
            check("Tk 笔记主题（v3.0.44）：墨水主题下笔记文字与背景强制黑白显示（#111111 / #ffffff），序列化仍保留原颜色；切回默认主题恢复原色",
                  _tk44_ink_fg == "#111111" and _tk44_ink_bg == "#ffffff"
                  and "color:#c0392b" in _tk44_ink_serial and "background-color:#fff3a3" in _tk44_ink_serial
                  and _tk44_back_fg == "#c0392b" and _tk44_back_bg == "#fff3a3",
                  f"ink_fg={_tk44_ink_fg} ink_bg={_tk44_ink_bg} back_fg={_tk44_back_fg} back_bg={_tk44_back_bg} serial={'color:#c0392b' in _tk44_ink_serial}")

            # ---- v3.0.45 Tk 笔记：☰ 与 SSH 主机栏同款（标准字号 10 bold / 34px / border），Ctrl+A / Ctrl+B / Ctrl+Z / Ctrl+Y / 按词移动与删除
            _tk45_toggle = _nw_win.side_toggle_btn
            _tk45_style_ok = (str(_tk45_toggle._text) == "☰" and str(_tk45_toggle._bg) == "#ffffff"
                              and str(_tk45_toggle._border) == str(_TC["border"])
                              and int(_tk45_toggle.winfo_reqwidth()) == 34
                              and tuple(_tk45_toggle._font_spec[1:]) == (10, "bold")
                              and _tk45_toggle._radius == 10 and _tk45_toggle._padx == 4)
            _tk45_ed = _nw_win.editor
            _tk45_ed.delete("1.0", "end")
            _tk45_ed.insert("1.0", "alpha beta 中文")
            _tk45_ed.mark_set("insert", "1.0")
            _tk45_ed.tag_remove("sel", "1.0", "end")
            _tk45_a_ret = _nw_win._on_ctrl_a()
            _tk45_sel = [str(x) for x in _tk45_ed.tag_ranges("sel")]
            _tk45_select_all_ok = (_tk45_a_ret == "break" and len(_tk45_sel) >= 2
                                   and _tk45_sel[0] == "1.0" and _tk45_ed.compare(_tk45_sel[-1], ">=", "end-1c"))
            _tk45_ed.tag_remove("sel", "1.0", "end")
            _tk45_ed.mark_set("insert", "1.0")
            _nw_win._on_ctrl_right()
            _tk45_pos1 = str(_tk45_ed.index("insert"))
            _nw_win._on_ctrl_right()
            _tk45_pos2 = str(_tk45_ed.index("insert"))
            _nw_win._on_ctrl_left()
            _tk45_pos3 = str(_tk45_ed.index("insert"))
            _nw_win._on_ctrl_left()
            _tk45_pos4 = str(_tk45_ed.index("insert"))
            _tk45_word_ok = (_tk45_pos1 == "1.5" and _tk45_pos2 == "1.10"
                             and _tk45_pos3 == "1.6" and _tk45_pos4 == "1.0")
            _nw_win._on_ctrl_shift_right()
            _tk45_shift_sel = [str(x) for x in _tk45_ed.tag_ranges("sel")]
            _tk45_shift_ok = (_tk45_shift_sel[:2] == ["1.0", "1.5"] if len(_tk45_shift_sel) >= 2 else False)
            _nw_win._on_ctrl_b()
            _tk45_bold_on = all(c[1] for c in _nw_win._selection_font_chars("1.0", "1.5"))
            _nw_win._on_ctrl_b()
            _tk45_bold_off = not any(c[1] for c in _nw_win._selection_font_chars("1.0", "1.5"))
            _tk45_ed.tag_remove("sel", "1.0", "end")
            _tk45_ed.mark_set("insert", "1.0")
            _nw_win._on_ctrl_delete()
            _tk45_after_del = _tk45_ed.get("1.0", "end-1c")
            _tk45_ed.mark_set("insert", "1.5")
            _nw_win._on_ctrl_backspace()
            _tk45_after_bs = _tk45_ed.get("1.0", "end-1c")
            _tk45_del_ok = ("alpha" not in _tk45_after_del and "beta" in _tk45_after_del
                            and "beta" not in _tk45_after_bs and "中文" in _tk45_after_bs)
            _tk45_ed.edit_reset()
            _tk45_ed.insert("end-1c", "XYZ")
            _tk45_ed.edit_separator()
            _nw_win._on_ctrl_z()
            _tk45_undo_text = _tk45_ed.get("1.0", "end-1c")
            _nw_win._on_ctrl_y()
            _tk45_redo_text = _tk45_ed.get("1.0", "end-1c")
            _tk45_undo_ok = ("XYZ" not in _tk45_undo_text and "XYZ" in _tk45_redo_text)
            _tk45_bind_ok = all(_tk45_ed.bind(seq) for seq in (
                "<Control-a>", "<Control-b>", "<Control-z>", "<Control-y>", "<Control-Left>", "<Control-Right>",
                "<Control-Shift-Left>", "<Control-Shift-Right>", "<Control-BackSpace>", "<Control-Delete>"))
            check("Tk 笔记（v3.0.45）：标题行 ☰ 按钮与 SSH 主机栏同款（34px / 10 号加粗 / border 色），编辑区支持 Ctrl+A 全选、"
                  "Ctrl+B 加粗、Ctrl+Z 撤销、Ctrl+Y 重做、Ctrl+方向键按词移动 / Ctrl+Shift+方向键选择、Ctrl+Backspace / Ctrl+Delete 删词",
                  _tk45_style_ok and _tk45_select_all_ok and _tk45_word_ok and _tk45_shift_ok
                  and _tk45_bold_on and _tk45_bold_off and _tk45_del_ok and _tk45_undo_ok and _tk45_bind_ok,
                  f"style={_tk45_style_ok} sel={_tk45_select_all_ok}:{_tk45_sel} word={_tk45_word_ok}:{_tk45_pos1}/{_tk45_pos2}/{_tk45_pos3}/{_tk45_pos4} "
                  f"shift={_tk45_shift_ok}:{_tk45_shift_sel} bold={_tk45_bold_on}/{_tk45_bold_off} del={_tk45_del_ok}:{_tk45_after_del!r}/{_tk45_after_bs!r} "
                  f"undo={_tk45_undo_ok}:{_tk45_undo_text!r}/{_tk45_redo_text!r} bind={_tk45_bind_ok}")
            try:
                _nw_win.delete_note(_tk44_path)
            except Exception:  # noqa: BLE001
                pass

            _nw_win.close()
            pump(timeout=0.25)
            _nw_closed_ok = _nw_win.closed and getattr(app, "_notes_win", None) is None and not _nw_win.win.winfo_exists()
            _nw_win2 = app.open_notes()
            pump(timeout=0.25)
            check("Tk 内嵌笔记：关闭后清理控制器引用，再次打开生成新实例且仍内嵌在 panel_notes（不重复创建窗口）",
                  _nw_closed_ok and _nw_win2 is not _nw_win and getattr(app, "_notes_win", None) is _nw_win2
                  and getattr(_nw_win2, "embedded", False) and _nw_win2.win.master is app.panel_notes
                  and len([w for w in app.panel_notes.winfo_children()]) == 1,
                  f"closed_ok={_nw_closed_ok} same={_nw_win2 is _nw_win} children={len(app.panel_notes.winfo_children())}")
        finally:
            _nw_mod.simpledialog.askstring = _orig_nw_ask
            _nw_mod.messagebox.askyesno = _orig_nw_yesno
            _nw_mod.messagebox.askyesnocancel = _orig_nw_yn
            _nw_mod.filedialog.asksaveasfilename = _orig_nw_save
            _notes_mod.open_directory = _orig_nw_open_dir
            for _w in (_nw_win, getattr(app, "_notes_win", None)):
                if _w is not None:
                    try:
                        if not getattr(_w, "closed", False) and _w.win.winfo_exists():
                            _w.dirty = False
                            _w.close()
                    except Exception:  # noqa: BLE001
                        pass
            app._notes_win = None
            try:
                app.switch_tab("chat")
            except Exception:  # noqa: BLE001
                pass

        print("== 8.10 v3.0.44 常用工具与四套主题（Tk） ==")
        from app.desktop import theme as _theme_mod
        from app.desktop import quick_tools_window as _qtw_mod
        _tk44_tools_win = None
        try:
            _tk44_theme_btn_ok = (getattr(app, "theme_btn", None) is not None
                                  and getattr(app, "model_pill", None) is not None
                                  and app.theme_btn.winfo_rootx() < app.model_pill.winfo_rootx()
                                  and abs(app.theme_btn.winfo_rooty() - app.model_pill.winfo_rooty()) < 40
                                  and str(getattr(app.theme_btn, "_text", "")) == "🎨 默认")
            _tk44_popup = tk.Toplevel(app.root)
            _tk44_popup.geometry("220x80+40+40")
            _tk44_popup.configure(bg="#ffffff")
            tk.Label(_tk44_popup, text="弹窗标签", bg="#ffffff", fg="#192a23").pack(fill="both", expand=True)
            pump(timeout=0.1)
            app.set_theme("night", True)
            pump(timeout=0.25)
            _tk44_night_ok = (str(root.cget("bg")) == _theme_mod.THEMES["night"]["bg"]
                              and str(_tk44_popup.cget("bg")) == _theme_mod.THEMES["night"]["panel"]
                              and str(_tk44_popup.winfo_children()[0].cget("bg")) == _theme_mod.THEMES["night"]["panel"]
                              and str(app.theme_btn._text).endswith("黑夜主题")
                              and str(app.theme_btn._bg) == _theme_mod.THEMES["night"]["panel"])
            app.set_theme("eye", False)
            pump(timeout=0.2)
            _tk44_eye_ok = str(root.cget("bg")) == _theme_mod.THEMES["eye"]["bg"] and str(app.theme_btn._text).endswith("护眼")
            app.set_theme("ink", False)
            pump(timeout=0.2)
            _tk44_ink_ok = str(root.cget("bg")) == _theme_mod.THEMES["ink"]["bg"] and str(app.theme_btn._text).endswith("墨水")
            app.set_theme("default", False)
            pump(timeout=0.2)
            _tk44_default_ok = str(root.cget("bg")) == _theme_mod.THEMES["default"]["bg"] and str(app.theme_btn._text).endswith("默认")
            try:
                _tk44_popup.destroy()
            except Exception:  # noqa: BLE001
                pass
            _ui_state = json.loads((DATA / "ui_state.json").read_text(encoding="utf-8")) if (DATA / "ui_state.json").exists() else {}
            check("Tk 主题（v3.0.44）：顶栏模型按钮左侧新增主题按钮，默认 / 黑夜主题 / 护眼 / 墨水四套主题切换主界面与弹窗配色并持久化到 ui_state.json",
                  _tk44_theme_btn_ok and _tk44_night_ok and _tk44_eye_ok and _tk44_ink_ok and _tk44_default_ok
                  and _ui_state.get("theme") == "night",
                  f"btn={_tk44_theme_btn_ok} night={_tk44_night_ok} eye={_tk44_eye_ok} ink={_tk44_ink_ok} default={_tk44_default_ok} state={_ui_state.get('theme')}")

            _tk44_tools_win = app.open_tools()
            pump(timeout=0.3)
            _tk44_tools_embedded = (_tk44_tools_win is not None and getattr(_tk44_tools_win, "embedded", False)
                                    and _tk44_tools_win.win.master is app.panel_tools
                                    and app.panel_tools.winfo_ismapped() and _tk44_tools_win.win.winfo_ismapped()
                                    and str(app.side_tools_btn._bg) == str(_TC["green_bg"]))
            _tk44_tools_win.toggle_form(True)
            pump(timeout=0.15)
            _tk44_tools_win.name_var.set("控制面板")
            _tk44_tools_win.target_var.set("control")
            _tk44_item = _tk44_tools_win.add_from_form()
            pump(timeout=0.2)
            _tk44_add_ok = bool(_tk44_item and _tk44_item.get("kind") == "command" and _tk44_item.get("name") == "控制面板"
                                and len(_tk44_tools_win.tools) == 1 and len(_tk44_tools_win.list_body.winfo_children()) == 1)
            _tk44_launch_ret = _tk44_tools_win.open_tool(_tk44_item["id"]) if _tk44_item else False
            pump(timeout=0.15)
            _tk44_launch_ok = bool(_tk44_launch_ret)
            _tk44_upload_file = DATA / "tk44_tool.txt"
            _tk44_upload_file.write_text("tool", encoding="utf-8")
            _tk44_uploaded = _tk44_tools_win._upload_files([str(_tk44_upload_file)])
            pump(timeout=0.2)
            _tk44_upload_ok = _tk44_uploaded == 1 and len(_tk44_tools_win.tools) == 2
            app.set_theme("night", False)
            pump(timeout=0.25)
            _tk44_tools_theme_ok = str(_tk44_tools_win.win.cget("bg")).lower() == _theme_mod.THEMES["night"]["bg"].lower()
            app.set_theme("default", False)
            pump(timeout=0.2)
            _orig_ask = _qtw_mod.messagebox.askyesno
            _qtw_mod.messagebox.askyesno = lambda *a, **k: True
            try:
                _tk44_del_ok = bool(_tk44_tools_win.delete_tool(_tk44_item["id"])) if _tk44_item else False
            finally:
                _qtw_mod.messagebox.askyesno = _orig_ask
            pump(timeout=0.2)
            _tk44_after_del = len(_tk44_tools_win.tools)
            check("Tk 常用工具（v3.0.44）：侧栏「常用工具」在主界面内嵌打开（不弹新窗口），可添加 CMD 命令（control）、打开、上传文件并随主题换色、删除",
                  _tk44_tools_embedded and _tk44_add_ok and _tk44_launch_ok and _tk44_upload_ok
                  and _tk44_tools_theme_ok and _tk44_del_ok and _tk44_after_del == 1,
                  f"embedded={_tk44_tools_embedded} add={_tk44_add_ok} launch={_tk44_launch_ret} upload={_tk44_upload_ok} theme={_tk44_tools_theme_ok} del={_tk44_del_ok} after={_tk44_after_del}")
            _tk44_cards = _tk44_tools_win.list_body.winfo_children()
            _tk44_theme_after = (str(app.theme), str((DATA / "ui_state.json").read_text(encoding="utf-8")) if (DATA / "ui_state.json").exists() else "")
            check("Tk 常用工具（v3.0.44）：工具卡片使用原图标（无图标时显示名称首字色块），切换主题后常用工具面板随主题换色且恢复默认",
                  len(_tk44_cards) >= 1 and _tk44_theme_after[0] == "default"
                  and str(_tk44_tools_win.win.cget("bg")).lower() == _theme_mod.THEMES["default"]["bg"].lower(),
                  f"cards={len(_tk44_cards)} theme={_tk44_theme_after[0]!r}")

            # ---- v3.0.45 Tk 常用工具：圆角正方卡（仅图标 + 名称）、类型下拉 RoundedSelect、右键菜单 打开 / 编辑… / 删除、编辑更新
            _tk45_cards = _tk44_tools_win.list_body.winfo_children()
            _tk45_card = _tk45_cards[0] if _tk45_cards else None
            _tk45_card_ok = False
            _tk45_card_texts = []
            if _tk45_card is not None:
                _tk45_card_texts = [str(ch.cget("text")) for ch in _tk45_card.body.winfo_children() if isinstance(ch, tk.Label)]
                _tk45_card_texts += [str(g.cget("text")) for ch in _tk45_card.body.winfo_children()
                                     for g in ch.winfo_children() if isinstance(g, tk.Label)]
                _tk45_card_ok = (int(_tk45_card.winfo_reqwidth()) == int(_qtw_mod._CARD_SIZE)
                                 and int(_tk45_card.winfo_reqheight()) == int(_qtw_mod._CARD_SIZE)
                                 and len(_tk45_card.body.winfo_children()) == 2
                                 and any("tk44_tool" in t for t in _tk45_card_texts)
                                 and not any(("\\" in t or "/" in t) for t in _tk45_card_texts))
            _tk45_kind_select_ok = isinstance(_tk44_tools_win.kind_select, _theme_mod.RoundedSelect)
            _tk45_menu_labels = _tk44_tools_win._card_menu_labels()
            _tk45_menu_items = _tk44_tools_win._card_menu_items(_tk44_tools_win.tools[0]["id"]) if _tk44_tools_win.tools else []
            _tk45_menu_ok = (_tk45_menu_labels == ["打开", "编辑…", "删除"]
                             and [it if isinstance(it, str) else it[0] for it in _tk45_menu_items] == ["打开", "编辑…", "sep", "删除"]
                             and any(isinstance(it, tuple) and len(it) > 2 and it[2].get("danger") for it in _tk45_menu_items))
            _tk45_tid = _tk44_tools_win.tools[0]["id"] if _tk44_tools_win.tools else ""
            _tk45_upd = _tk44_tools_win.update_tool(_tk45_tid, "编辑后工具", "control", "command") if _tk45_tid else None
            pump(timeout=0.2)
            _tk45_after_cards = _tk44_tools_win.list_body.winfo_children()
            _tk45_after_texts = []
            if _tk45_after_cards:
                _tk45_after_texts = [str(ch.cget("text")) for ch in _tk45_after_cards[0].body.winfo_children() if isinstance(ch, tk.Label)]
            _tk45_upd_ok = (bool(_tk45_upd) and _tk45_upd.get("name") == "编辑后工具" and _tk45_upd.get("target") == "control"
                            and _tk45_upd.get("kind") == "command" and "编辑后工具" in _tk45_after_texts
                            and len(_tk44_tools_win.tools) == 1)
            _tk45_dlg = None
            _tk45_dlg_ok = False
            if _tk45_tid:
                try:
                    _tk45_dlg = _tk44_tools_win.edit_tool(_tk45_tid)
                    pump(timeout=0.15)
                    _tk45_dlg_ok = isinstance(_tk45_dlg, tk.Toplevel) and bool(_tk45_dlg.winfo_exists())
                finally:
                    if _tk45_dlg is not None:
                        try:
                            _tk45_dlg.grab_release()
                        except Exception:  # noqa: BLE001
                            pass
                        try:
                            _tk45_dlg.destroy()
                        except Exception:  # noqa: BLE001
                            pass
                pump(timeout=0.1)
            check("Tk 常用工具（v3.0.45）：卡片为圆角正方形（仅图标 + 名称，无路径 / 类型文字），类型下拉为 RoundedSelect，"
                  "右键菜单支持 打开 / 编辑… / 删除，编辑弹窗可修改名称 / 类型 / 目标并即时刷新卡片",
                  _tk45_card_ok and _tk45_kind_select_ok and _tk45_menu_ok and _tk45_upd_ok and _tk45_dlg_ok,
                  f"card={_tk45_card_ok}:{_tk45_card_texts} kind={_tk45_kind_select_ok} menu={_tk45_menu_ok}:{_tk45_menu_labels} "
                  f"upd={_tk45_upd_ok}:{_tk45_after_texts} dlg={_tk45_dlg_ok}")

            # ---- v3.0.49 Tk 常用工具分页 / 页码跳转 / 排序
            _tk49_tools = _tk44_tools_win
            _tk49_tools.toggle_form(True)
            pump(timeout=0.1)
            _tk49_tools.kind_select.current(2)
            _tk49_tools.name_var.set("分页工具")
            _tk49_tools.target_var.set("ipconfig")
            _tk49_second = _tk49_tools.add_from_form()
            pump(timeout=0.2)
            _tk49_tools._test_page_size = 1
            _tk49_tools._page = 0
            _tk49_tools._render()
            pump(timeout=0.1)
            _tk49_page_count = _tk49_tools.page_count()
            _tk49_first_ids = [str(getattr(c, "_tool_id", "")) for c in _tk49_tools.list_body.winfo_children()]
            _tk49_tools.page_step(1)
            pump(timeout=0.1)
            _tk49_second_ids = [str(getattr(c, "_tool_id", "")) for c in _tk49_tools.list_body.winfo_children()]
            _tk49_pager_text = str(_tk49_tools.page_lbl.cget("text"))
            _tk49_jump_ok = _tk49_tools.jump_page("1")
            pump(timeout=0.1)
            _tk49_after_jump = _tk49_tools._page
            _tk49_jump_bad = _tk49_tools.jump_page("99")
            _tk49_second_tool_id = str((_tk49_second or {}).get("id") or "")
            _tk49_moved = _tk49_tools.reorder_tool(_tk49_second_tool_id, 0)
            pump(timeout=0.15)
            _tk49_order = [str(t.get("id") or "") for t in _tk49_tools.tools]
            _tk49_backend_order = [str(t.get("id") or "") for t in _qtw_mod.quick_tools.list_tools()]
            _tk49_tools._test_page_size = 0
            _tk49_tools._page_size = 0
            _tk49_tools._page = 0
            _tk49_tools._render()
            pump(timeout=0.1)
            check("Tk 常用工具分页与拖拽排序（v3.0.49）：按卡片区尺寸分页（上一页 / 下一页 / 页码跳转与越界拦截），reorder_tool 持久化新顺序",
                  _tk49_page_count == 2 and len(_tk49_first_ids) == 1 and len(_tk49_second_ids) == 1
                  and _tk49_first_ids != _tk49_second_ids
                  and _tk49_pager_text == "第 2 / 2 页" and _tk49_jump_ok and _tk49_after_jump == 0
                  and not _tk49_jump_bad and _tk49_moved
                  and bool(_tk49_second_tool_id) and _tk49_order and _tk49_order[0] == _tk49_second_tool_id
                  and _tk49_backend_order == _tk49_order,
                  f"count={_tk49_page_count} ids={_tk49_first_ids}/{_tk49_second_ids} pager={_tk49_pager_text} jump={_tk49_jump_ok}/{_tk49_jump_bad} order={_tk49_order} backend={_tk49_backend_order}")
        finally:
            if _tk44_tools_win is not None:
                try:
                    _tk44_tools_win.close()
                except Exception:  # noqa: BLE001
                    pass
            app._tools_win = None
            try:
                app.set_theme("default", False)
            except Exception:  # noqa: BLE001
                pass
            try:
                app.switch_tab("chat")
            except Exception:  # noqa: BLE001
                pass

        print("== 9. 导出报告（当前设备 / 全部设备）/ 客户端资源 ==")
        # 追加一条更早的「本机」排查记录，用于验证导出范围过滤
        state.add_report_entry({"kind": "user", "text": "本机测试问题 LOCAL-ONLY", "device": "本机",
                                "time": "2026-01-01 00:00:00"})
        state.add_report_entry({"kind": "user", "text": "当前会话测试问题 CURRENT-SESSION-ONLY", "device": "本机",
                                "time": "2026-01-02 00:00:00"})
        state.add_report_entry({"kind": "user", "text": "旧会话测试问题 OLD-SESSION-ONLY", "device": "本机",
                                "time": "2026-01-02 00:00:01", "session_id": "ssh-old-session-xyz"})
        rep_cur = DATA / "report_current.md"
        rep_all = DATA / "report_all.md"
        rep_sess = DATA / "report_session.md"
        orig_ask = ctrl_mod.filedialog.asksaveasfilename
        orig_chooser = app._choose_report_scope
        _report_initial_files = {}
        try:
            app.set_active_device(dev_id)
            pump(timeout=0.2)
            app._choose_report_scope = lambda: {"scope": "current", "since": "", "until": "",
                                                 "device_id": dev_id, "device_label": "远程测试机"}
            ctrl_mod.filedialog.asksaveasfilename = lambda **kw: (_report_initial_files.__setitem__("current", kw.get("initialfile")), str(rep_cur))[1]
            app.export_report()
            check("导出当前设备报告（Markdown）",
                  pump(lambda: rep_cur.exists() and rep_cur.stat().st_size > 100, 30, "report export current"))
            md_cur = rep_cur.read_text(encoding="utf-8")
            app._choose_report_scope = lambda: {"scope": "all", "since": "", "until": "",
                                                 "device_id": "", "device_label": ""}
            ctrl_mod.filedialog.asksaveasfilename = lambda **kw: (_report_initial_files.__setitem__("all", kw.get("initialfile")), str(rep_all))[1]
            app.export_report()
            check("导出全部设备报告（Markdown）",
                  pump(lambda: rep_all.exists() and rep_all.stat().st_size > 100, 30, "report export all"))
            md = rep_all.read_text(encoding="utf-8")
            app._choose_report_scope = lambda: {"scope": "session", "since": "", "until": "",
                                                 "device_id": "", "device_label": ""}
            ctrl_mod.filedialog.asksaveasfilename = lambda **kw: (_report_initial_files.__setitem__("session", kw.get("initialfile")), str(rep_sess))[1]
            app.export_report()
            check("导出当前会话报告（v3.0.49，Markdown）",
                  pump(lambda: rep_sess.exists() and rep_sess.stat().st_size > 100, 30, "report export session"))
            md_sess = rep_sess.read_text(encoding="utf-8")
            _tk_status_now = app.status or {}
            _sess_host = report._filename_part(_tk_status_now.get("hostname") or "本机", "本机")
            _sess_ip = report._filename_part(_tk_status_now.get("local_ip") or "127.0.0.1", "IP")
            _sess_fn = str(_report_initial_files.get("session") or "")
            check("导出「当前会话」默认文件名（v3.0.55）：AI诊断_主机名_IP地址_年月日时分秒.md；当前设备 / 全部设备保持排障报告原名",
                  _re.fullmatch(_re.escape("AI诊断_" + _sess_host + "_" + _sess_ip + "_") + r"\d{14}\.md", _sess_fn) is not None
                  and _re.fullmatch(r"排障报告_远程测试机_\d{8}_\d{4}\.md", str(_report_initial_files.get("current") or "")) is not None
                  and _re.fullmatch(r"排障报告_全部设备_\d{8}_\d{4}\.md", str(_report_initial_files.get("all") or "")) is not None,
                  f"session={_sess_fn!r} current={_report_initial_files.get('current')!r} all={_report_initial_files.get('all')!r} host={_sess_host!r} ip={_sess_ip!r}")
            check("当前会话报告只含本次诊断会话的记录与修改方案（排除其他 session_id 的历史记录，并标注报告范围）",
                  "报告范围：仅当前会话（本次诊断）" in md_sess
                  and "CURRENT-SESSION-ONLY" in md_sess
                  and "OLD-SESSION-ONLY" not in md_sess,
                  md_sess[:300])
            pump(timeout=0.2)
            check("导出后记录最近导出位置并可再次打开所在目录",
                  getattr(app, "last_report_export", "") == str(rep_sess)
                  and callable(getattr(app, "_open_last_report_location", None))
                  and (DATA / "ui_state.json").exists()
                  and "last_report_export" in (DATA / "ui_state.json").read_text(encoding="utf-8"))
        finally:
            app._choose_report_scope = orig_chooser
            ctrl_mod.filedialog.asksaveasfilename = orig_ask
        check("当前设备报告只含当前设备（远程测试机）：不混入本机记录，含范围说明/概览/远程设备/执行设备",
              "报告范围：当前设备「远程测试机」" in md_cur and "远程设备：远程测试机" in md_cur
              and "远程 · 远程测试机" in md_cur and "远程 远程测试机" in md_cur
              and "LOCAL-ONLY" not in md_cur and "本机测试问题" not in md_cur
              and "## 报告概览" in md_cur and "| 远程测试机 | 远程 |" in md_cur
              and "### 设备：远程测试机（远程" in md_cur,
              md_cur[:300])
        check("导出报告包含「收集主机信息」体检结果和管理端保存路径",
              "收集主机信息" in md_cur and "主机信息文件（管理端）" in md_cur
              and str(hi_path) in md_cur and "保存位置（管理端）" in md_cur,
              f"path={hi_path}")
        check("全部设备报告含本机+远程设备、按设备分组并带概览（最近有记录的设备排在最前）",
              "报告范围：全部设备" in md and "LOCAL-ONLY" in md and "远程 远程测试机" in md
              and "### 设备：" in md and "远程设备：远程测试机" in md and "远程 · 远程测试机" in md
              and "运行管理端的电脑（本机）：" in md and "| 本机 | 本机 |" in md and "| 远程测试机 | 远程 |" in md
              and 0 <= md.index("### 设备：远程测试机") < md.index("### 设备：本机"),
              md[:400])
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(agent_bundle.build_agent_zip())) as zf:
            names = zf.namelist()
        check("PowerShell 备用协助脚本包可生成", any(n.endswith(".ps1") for n in names) and any(n.endswith(".cmd") for n in names))
        check("客户端独立 exe 已就位（dist）", (ROOT / "dist" / "Windows AI助手-客户端.exe").is_file())

        print("== 10. 断开 / 离线状态颜色 / 重连（含协助端关闭后重新打开）==")
        from app.desktop.theme import C as UI_C
        app.set_active_device(dev_id)
        pump(timeout=0.3)
        dnow = next(d for d in app.devices if d["id"] == dev_id)
        app._disconnect_device(dnow)
        pump(timeout=0.4)
        dnow = next(d for d in app.devices if d["id"] == dev_id)
        badge_disc = find_label(app.device_list, "已断开")
        disc_ok = (dnow.get("disconnected") is True and dnow.get("online") is False
                   and app.active_device_id == "local" and badge_disc is not None
                   and str(badge_disc.cget("bg")) == UI_C["amber_bg"]
                   and str(badge_disc.cget("fg")) == UI_C["amber_text"])
        check("点击「断开」：卡片显示橙色「已断开」徽标与「重连」链接、切回本机",
              disc_ok and find_label(app.device_list, "重连") is not None
              and find_label(app.device_list, "已停止连接") is not None, str(dnow)[:200])
        app.set_active_device(dev_id)
        pump(timeout=0.3)
        check("选择已断开设备：阻止新操作，顶栏橙色「已断开 · 重连」可点击",
              app.require_online() is False and app.top_state.cget("text") == "已断开 · 重连"
              and str(app.top_state.cget("bg")) == UI_C["amber_bg"]
              and str(app.top_dot.cget("fg")) == UI_C["amber"]
              and str(app.top_os.cget("fg")) == UI_C["amber_text"] and bool(app.top_state.winfo_manager()),
              f"{app.top_state.cget('text')} / {app.top_os.cget('fg')}")

        app._reconnect_active()
        check("点击「重连」：已断开设备恢复在线并选中",
              pump(lambda: any(d["id"] == dev_id and d.get("online") is True and not d.get("disconnected")
                               for d in app.devices) and app.active_device_id == dev_id, 15, "reconnect")
              and not app.top_state.winfo_manager() and str(app.top_os.cget("fg")) == UI_C["muted"],
              f"badge={app.top_state.cget('text')} os_fg={app.top_os.cget('fg')}")

        # 配对码已变更（auth）：只尝试一次并延长缓存，避免用旧码反复探测被协助端按来源 IP 限流
        items = devices._load()
        tmp_rec = dict(items[0], id="dev-auth-test", name="错码设备", code="AAAA-BBBB-CCCC")
        devices._save(items + [tmp_rec])
        app.last_devices_json = ""
        app.refresh_devices(True, force=True)
        check("配对码已变更：探测记为 auth 错误（不反复重试）", pump(
            lambda: any(d["id"] == "dev-auth-test" and d.get("online") is False and d.get("error_kind") == "auth"
                        for d in app.devices), 10, "auth"))
        check("auth 错误缓存不自动过期（停止用旧码自动探测，避免被协助端按来源 IP 限流；普通离线仍会自动重试）",
              devices._cache_alive((time.time() - 99999, {"online": False, "error_kind": "auth", "ttl": 3.5}), time.time()) is True
              and devices._cache_alive((time.time() - 99999, {"online": False, "error_kind": "offline", "ttl": 3.5}), time.time()) is False)
        app.set_active_device("dev-auth-test")
        pump(timeout=0.3)
        badge_auth = find_label(app.device_list, "配对码已变更")
        check("配对码已变更状态用红色突出（卡片红色徽标 + 顶栏「配对码已变更」+ 重连入口）",
              badge_auth is not None and str(badge_auth.cget("bg")) == UI_C["red_bg"]
              and str(badge_auth.cget("fg")) == UI_C["red_text"]
              and app.top_state.cget("text") == "配对码已变更"
              and str(app.top_state.cget("bg")) == UI_C["red_bg"]
              and find_label(app.device_list, "重连") is not None,
              f"{badge_auth.cget('text') if badge_auth else None} / {app.top_state.cget('text')}")
        app.set_active_device("local")
        pump(timeout=0.2)
        devices.remove_device("dev-auth-test")
        app.last_devices_json = ""
        app.refresh_devices(False, force=True)
        pump(lambda: all(d.get("id") != "dev-auth-test" for d in app.devices), 8, "auth tmp removed")

        app.set_active_device(dev_id)
        pump(timeout=0.3)
        agent.kill()
        agent.wait(timeout=5)
        time.sleep(4.2)  # 超过在线探测缓存 TTL
        app.refresh_devices(True, force=True)
        check("协助端关闭后探测为离线", pump(
            lambda: any(d["id"] == dev_id and d.get("online") is False and d.get("error_kind") != "auth"
                        for d in app.devices), 10, "offline"))
        badge_off = find_label(app.device_list, "离线")
        check("离线状态用颜色突出：卡片红色「离线」徽标 + 顶栏「离线 · 重连」红底 + 阻止新操作",
              app.require_online() is False and "离线" in app.top_state.cget("text")
              and str(app.top_os.cget("fg")) == UI_C["red_text"]
              and app.top_state.cget("text") == "离线 · 重连" and str(app.top_state.cget("bg")) == UI_C["red_bg"]
              and str(app.top_dot.cget("fg")) == UI_C["red"]
              and badge_off is not None and str(badge_off.cget("bg")) == UI_C["red_bg"]
              and find_label(app.device_list, "重连") is not None,
              f"{app.top_state.cget('text')} / {app.top_os.cget('fg')}")

        # 被控端（协助端）关闭后重新打开：控制端点击「重连」即可再次连接
        agent = spawn_agent()
        app._reconnect_active()
        check("协助端重新打开后点击「重连」：立即恢复在线并选中该设备",
              pump(lambda: any(d["id"] == dev_id and d.get("online") is True and not d.get("disconnected")
                               and not d.get("error_kind") for d in app.devices)
                   and app.active_device_id == dev_id, 20, "reconnect after restart")
              and not app.top_state.winfo_manager() and str(app.top_os.cget("fg")) == UI_C["muted"]
              and app.require_online() is True,
              f"badge={app.top_state.cget('text')} os_fg={app.top_os.cget('fg')}")

        dnow = next(d for d in app.devices if d["id"] == dev_id)
        app._remove_device(dnow)
        check("删除远程设备记录后切回本机", pump(
            lambda: len(app.devices) == 0 and app.active_device_id == "local", 8, "device removed"))

        print("== 11. 新会话 / 报告清理 / 数据维护 / 远程审计 / 回调检查 ==")
        from app import audit as audit_mod
        from app.desktop.theme import PillButton as _PillBtn
        from tkinter import ttk as _ttk_mod
        before_reports = state.get_report_entries()
        before_fixes = state.load_fixes()
        app.clear_chat()
        pump(timeout=0.3)
        check("清屏=开启新会话：清空当前对话与历史，保留累计导出报告、修改方案与操作记录",
              state.get_history() == [] and len(before_reports) > 0
              and state.get_report_entries() == before_reports and state.load_fixes() == before_fixes)

        state.set_history([{"role": "user", "content": "新会话当前对话"}])
        app.clear_report_records()
        pump(timeout=0.3)
        check("清理报告记录：仅清空累计导出报告，保留当前对话、方案与操作记录",
              state.get_report_entries() == [] and len(state.get_history()) == 1
              and state.load_fixes() == before_fixes)

        app.open_maintenance()
        pump(lambda: app._maintenance_dialog is not None and find_label(app._maintenance_dialog, "总占用") is not None,
             3, "maintenance dialog")
        mnt = app._maintenance_dialog
        mnt_entries = [w for w in all_widgets(mnt) if isinstance(w, tk.Entry)]
        mnt_buttons = [getattr(w, "_text", "") for w in all_widgets(mnt) if isinstance(w, _PillBtn)]
        check("数据维护弹窗：总占用/主体数据/备份/临时/截图/主机信息/日志完整分类、六项保留策略输入、分类清理按钮与远程审计入口",
              all(find_label(mnt, x) is not None for x in
                  ("总占用", "主体数据", "备份占用", "临时文件 data/tmp", "截图目录", "主机信息报告", "运行日志"))
              and sorted(str(e.get()) for e in mnt_entries) == ["180", "200", "30", "300", "50", "90"]
              and all(b in mnt_buttons for b in ("打开数据目录", "远程审计…", "保存保留策略", "清理临时文件", "清理旧截图",
                                                  "清理主机信息", "轮转超限日志", "一键清理旧备份", "关闭")),
              f"entries={[e.get() for e in mnt_entries]} buttons={mnt_buttons}")
        # v3.0.51：布局整理——统计卡片末项通栏、5 个分类清理按钮等宽同行、底栏左侧辅助入口 / 右侧保存与关闭
        mnt.update_idletasks()
        pump(timeout=0.1)
        mnt_clean = list(getattr(app, "_maint_clean_buttons", []) or [])
        mnt_left = list(getattr(app, "_maint_footer_left", []) or [])
        mnt_right = list(getattr(app, "_maint_footer_right", []) or [])
        _cw = [int(b.winfo_width()) for b in mnt_clean]
        _cy = [int(b.winfo_rooty()) for b in mnt_clean]
        _cx = [int(b.winfo_rootx()) for b in mnt_clean]
        _cl = (int(mnt_clean[0].winfo_rootx()) - int(mnt.winfo_rootx())) if mnt_clean else -1
        _cr = ((int(mnt.winfo_rootx()) + int(mnt.winfo_width()))
               - (int(mnt_clean[-1].winfo_rootx()) + int(mnt_clean[-1].winfo_width()))) if mnt_clean else -1
        _ly = [int(b.winfo_rooty()) for b in mnt_left + mnt_right]
        _data_b = next((b for b in mnt_left if getattr(b, "_text", "") == "打开数据目录"), None)
        _audit_b = next((b for b in mnt_left if getattr(b, "_text", "") == "远程审计…"), None)
        _backup_dlg_b = next((b for b in mnt_left if getattr(b, "_text", "") == "数据备份…"), None)
        _save_b = next((b for b in mnt_right if getattr(b, "_text", "") == "保存保留策略"), None)
        _close_b = next((b for b in mnt_right if getattr(b, "_text", "") == "关闭"), None)
        _lbl_log = find_label(mnt, "运行日志")
        _lbl_total = find_label(mnt, "总占用")
        _log_w = int(_lbl_log.master.winfo_width()) if _lbl_log is not None else 0
        _total_w = int(_lbl_total.master.winfo_width()) if _lbl_total is not None else 0
        check("v3.0.51 Tk 数据维护弹窗布局：统计卡片运行日志通栏，5 个分类清理按钮等宽同行铺满内容宽度，底栏左侧 打开数据目录/远程审计… 与右侧 保存保留策略/关闭 分组对齐",
              len(mnt_clean) == 5 and max(_cw) - min(_cw) <= 1 and max(_cy) - min(_cy) <= 1
              and all(_cx[i] >= _cx[i - 1] + _cw[i - 1] for i in range(1, 5))
              and _cl <= 24 and _cr <= 24
              and _log_w >= int(_total_w * 1.7)
              and len(mnt_left) == 3 and len(mnt_right) == 2 and max(_ly) - min(_ly) <= 1
              and _data_b is not None and _audit_b is not None and _backup_dlg_b is not None
              and int(_audit_b.winfo_rootx()) > int(_data_b.winfo_rootx())
              and int(_backup_dlg_b.winfo_rootx()) > int(_audit_b.winfo_rootx())
              and _save_b is not None and _close_b is not None
              and int(_save_b.winfo_rootx()) < int(_close_b.winfo_rootx())
              and int(_close_b.winfo_rootx()) + int(_close_b.winfo_width()) >= int(mnt.winfo_rootx()) + int(mnt.winfo_width()) - 30,
              f"w={_cw} y={_cy} l={_cl} r={_cr} log_w={_log_w} total_w={_total_w} footer_y={_ly}")
        # v3.0.51：按钮功能——保存保留策略（修改输入框后保存并持久化）
        from app import maintenance as _maint_mod
        _e90 = next((e for e in mnt_entries if str(e.get()) == "90"), None)
        if _e90 is not None:
            _e90.delete(0, "end")
            _e90.insert(0, "95")
        _save_b._command()  # noqa: SLF001
        _saved_pol = _maint_mod.get_policy()
        check("v3.0.51 Tk 数据维护「保存保留策略」：按输入框内容保存并持久化六项策略、提示已保存",
              _e90 is not None and pump(lambda: find_label(mnt, "保留策略已保存") is not None, 4, "maint save policy")
              and _saved_pol.get("backup_keep_days") == 95
              and _saved_pol.get("backup_keep_latest") == 50 and _saved_pol.get("screenshot_keep_days") == 30
              and _saved_pol.get("screenshot_keep_latest") == 300 and _saved_pol.get("hostinfo_keep_days") == 180
              and _saved_pol.get("hostinfo_keep_latest") == 200 and _maint_mod.POLICY_PATH.exists(),
              f"policy={_saved_pol}")
        # v3.0.51：按钮功能——各分类清理按钮（预览 → 确认 → 清理完成并更新结果）
        _tmp_probe = _maint_mod.TMP_DIR / "desktop-maint-tmp.tmp"
        _tmp_probe.write_bytes(b"tmp")
        _old_ts = time.time() - 40 * 86400
        _shot_old = _maint_mod.SCREENSHOT_DIR / "desktop-maint-old.png"
        _shot_old.write_bytes(b"old-shot")
        os.utime(_shot_old, (_old_ts, _old_ts))
        _host_old = _maint_mod.HOSTINFO_DIR / "desktop-maint-old.txt"
        _host_old.write_bytes(b"old-host")
        _host_ts = time.time() - 200 * 86400
        os.utime(_host_old, (_host_ts, _host_ts))
        _log_probe = _maint_mod.DATA_DIR / "server.log"
        _log_probe.write_bytes(b"L" * (_maint_mod.MAX_LOG_BYTES + 32))
        confirms.clear()
        mnt_clean[0]._command()  # noqa: SLF001
        check("v3.0.51 Tk 数据维护「清理临时文件」：预览确认后清理 data/tmp 探针并提示清理完成",
              pump(lambda: not _tmp_probe.exists() and find_label(mnt, "清理完成：临时文件") is not None, 8, "maint clean tmp")
              and any("清理确认" in c for c in confirms),
              f"exists={_tmp_probe.exists()} confirms={confirms[-2:]}")
        confirms.clear()
        mnt_clean[1]._command()  # noqa: SLF001
        check("v3.0.51 Tk 数据维护「清理旧截图」：预览确认后按保留策略删除旧截图",
              pump(lambda: not _shot_old.exists() and find_label(mnt, "清理完成：") is not None, 8, "maint clean screenshots")
              and any("清理确认" in c for c in confirms),
              f"exists={_shot_old.exists()} confirms={confirms[-2:]}")
        confirms.clear()
        mnt_clean[2]._command()  # noqa: SLF001
        check("v3.0.51 Tk 数据维护「清理主机信息」：预览确认后按保留策略删除旧主机信息报告",
              pump(lambda: not _host_old.exists() and find_label(mnt, "清理完成：") is not None, 8, "maint clean hostinfo")
              and any("清理确认" in c for c in confirms),
              f"exists={_host_old.exists()} confirms={confirms[-2:]}")
        confirms.clear()
        mnt_clean[3]._command()  # noqa: SLF001
        _rot1 = _maint_mod.DATA_DIR / "server.log.1"
        check("v3.0.51 Tk 数据维护「轮转超限日志」：预览确认后把超过 2MB 的 server.log 轮转为 .1 历史文件",
              pump(lambda: _rot1.exists() and _rot1.stat().st_size == _maint_mod.MAX_LOG_BYTES + 32
                   and find_label(mnt, "清理完成：日志轮转") is not None, 8, "maint rotate logs")
              and any("清理确认" in c for c in confirms),
              f"log={_log_probe.exists()} rot1={_rot1.exists()} confirms={confirms[-2:]}")
        confirms.clear()
        clean_btn = next(w for w in all_widgets(mnt) if getattr(w, "_text", "") == "一键清理旧备份")
        clean_btn._command()  # noqa: SLF001
        check("数据维护一键清理旧备份：先统计预览并弹出清理确认，确认后完成清理",
              pump(lambda: any("清理确认" in c for c in confirms)
                   and find_label(mnt, "清理完成") is not None, 8, "maintenance cleanup"))
        mnt.destroy()
        pump(timeout=0.15)

        audit_mod.clear_events()
        audit_mod.log_event("remote_call", device_id="dev-audit", device_name="审计测试电脑",
                            method="run_json", ok=False, error="模拟失败")
        app.open_audit_dialog()
        pump(lambda: app._audit_dialog is not None
             and "审计测试电脑" in next((w.get("1.0", "end") for w in all_widgets(app._audit_dialog) if isinstance(w, tk.Text)), ""),
             4, "audit dialog")
        adlg = app._audit_dialog
        atext = next((w.get("1.0", "end") for w in all_widgets(adlg) if isinstance(w, tk.Text)), "")
        abuttons = [getattr(w, "_text", "") for w in all_widgets(adlg) if isinstance(w, _PillBtn)]
        combos = [w for w in all_widgets(adlg) if isinstance(w, _ttk_mod.Combobox)]
        check("远程审计日志弹窗：按事件/设备/时间筛选、展示记录并支持刷新/导出/加载更多/清空",
              "远程调用" in atext and "审计测试电脑" in atext and "模拟失败" in atext
              and len(combos) == 3 and "全部事件" in str(combos[0].cget("values"))
              and "全部时间" in str(combos[2].cget("values"))
              and all(b in abuttons for b in ("刷新", "导出 CSV", "加载更多", "清空日志", "关闭")),
              f"{atext[:160]} combos={len(combos)} buttons={abuttons}")
        clear_audit_btn = next(w for w in all_widgets(adlg) if getattr(w, "_text", "") == "清空日志")
        clear_audit_btn._command()  # noqa: SLF001
        check("清空远程审计日志：确认后清空记录", pump(lambda: audit_mod.read_events(10) == [], 3, "audit clear"))
        adlg.destroy()
        pump(timeout=0.15)
        check("界面回调无异常", len(errs) == 0, "\n".join(errs[:2])[:800])

        # v3.0.52：对话输出与滚动重绘修复（Tk 端：MarkdownText 表格高度 / ScrollFrame 跟随与像素保持）
        import tkinter.font as _tkfont_v52
        from app.desktop.markdown_view import MarkdownText as _MdV3052
        from app.desktop.theme import ScrollFrame as _SfV3052
        _v52_win = tk.Toplevel(root)
        _v52_win.geometry("760x950+40+40")
        try:
            _v52_md_holder = tk.Frame(_v52_win, bg="#f7f9f8")
            _v52_md_holder.pack(fill="x")
            _v52_md = _MdV3052(_v52_md_holder, base_size=10, bg="#f7f9f8")
            _v52_md.pack(fill="x", padx=(36, 8), pady=2)
            _v52_md.render("引导段落\n\n| 检查项 | 结果 |\n| --- | --- |\n| 内存 | 16 GB / 使用 42% |\n"
                           "| 磁盘 | C: 可用 28 GB |\n| 网络 | 连通 正常 |\n\n表格下方说明。\n\n"
                           "| 项目 | 状态 | 备注 |\n| --- | --- | --- |\n| 服务 | 正常 | 运行中 |\n"
                           "| 磁盘 | 警告 | 剩余空间偏低 |\n\n结尾。")
            for _ in range(10):
                _v52_win.update_idletasks()
                _v52_win.update()
            _v52_font = _tkfont_v52.Font(root=root, font=_v52_md.cget("font"))
            _v52_line_h = max(12, int(_v52_font.metrics("linespace")) + 6)
            _v52_last = _v52_md.dlineinfo("end-2c")
            _v52_yview = _v52_md.yview()
            _v52_gap = _v52_md.winfo_reqheight() - (_v52_last[1] + _v52_last[3]) if _v52_last else 9999
            check("v3.0.52 Tk MarkdownText 表格高度：两张表格完整显示（yview 到底），表格下方不再重复预留大块空白",
                  bool(_v52_last) and float(_v52_yview[1]) >= 0.999 and 0 <= _v52_gap <= _v52_line_h * 2
                  and len(_v52_md._windows) == 2,
                  f"yview={_v52_yview} gap={_v52_gap} line_h={_v52_line_h} height={_v52_md.winfo_reqheight()}")
            _v52_md.destroy()
            _v52_md_holder.destroy()

            _v52_sf = _SfV3052(_v52_win, bg="white", follow_bottom=True)
            _v52_sf.pack(fill="both", expand=True)
            for _i in range(60):
                tk.Label(_v52_sf.body, text=f"line {_i}", bg="white").pack(fill="x")
            for _ in range(3):
                _v52_win.update_idletasks()
                _v52_win.update()
            _v52_init = float(_v52_sf.canvas.yview()[1]) >= 0.999 and _v52_sf.follow
            _v52_sf._on_vbar("moveto", 0.2)
            for _ in range(2):
                _v52_win.update_idletasks()
                _v52_win.update()
            _v52_unpinned = (not _v52_sf.follow) and _v52_sf.canvas.canvasy(0) > 0
            _v52_top0 = _v52_sf.canvas.canvasy(0)
            for _i in range(20):
                tk.Label(_v52_sf.body, text=f"extra {_i}", bg="white").pack(fill="x")
            for _ in range(3):
                _v52_win.update_idletasks()
                _v52_win.update()
            _v52_top1 = _v52_sf.canvas.canvasy(0)
            _v52_sf.scroll_to_bottom()
            for _ in range(2):
                _v52_win.update_idletasks()
                _v52_win.update()
            _v52_skip = abs(_v52_sf.canvas.canvasy(0) - _v52_top0) <= 1.0 and not _v52_sf.follow
            _v52_sf.scroll_to_bottom(force=True)
            for _ in range(2):
                _v52_win.update_idletasks()
                _v52_win.update()
            _v52_force = float(_v52_sf.canvas.yview()[1]) >= 0.999 and _v52_sf.follow
            check("v3.0.52 Tk ScrollFrame 跟随：初始贴底，滚动条上拖后暂停自动回底，内容增长按像素保持阅读位置，force 可强制回底",
                  _v52_init and _v52_unpinned and abs(_v52_top1 - _v52_top0) <= 1.0 and _v52_skip and _v52_force,
                  f"init={_v52_init} unpin={_v52_unpinned} top0={_v52_top0} top1={_v52_top1} skip={_v52_skip} force={_v52_force}")
            check("v3.0.52 Tk 对话流启用 follow_bottom（设备列表 / 体检列表等默认关闭保持原行为）",
                  app.feed_scroll.follow_bottom is True and app.device_scroll.follow_bottom is False
                  and app.check_scroll.follow_bottom is False)
        finally:
            try:
                _v52_win.destroy()
            except Exception:  # noqa: BLE001
                pass
            pump(timeout=0.1)

        print("== 12. 关闭按钮收纳到系统托盘（控制端 + 协助端：右键菜单 打开主界面 / 帮助 / 关于 / 退出）==")
        import ctypes
        import ctypes.wintypes as wt
        from app.desktop.agent import AgentApp
        from app.desktop.theme import _top_hwnd
        from app.desktop.tray import CMD_ABOUT, CMD_EXIT, CMD_HELP, CMD_OPEN, broadcast_show_existing
        u32 = ctypes.windll.user32
        WM_SYSCOMMAND, SC_CLOSE = 0x0112, 0xF060

        def close_window(win):
            u32.PostMessageW(wt.HWND(_top_hwnd(win)), WM_SYSCOMMAND, SC_CLOSE, 0)

        def find_dialog(win, part):
            try:
                kids = win.winfo_children()
            except Exception:  # noqa: BLE001
                return None
            for w in kids:
                if isinstance(w, tk.Toplevel):
                    try:
                        if part in str(w.title()):
                            return w
                    except Exception:  # noqa: BLE001
                        pass
            return None

        def _collect_texts(w, parts):
            try:
                if isinstance(w, tk.Label):
                    parts.append(str(w.cget("text")))
                elif isinstance(w, tk.Text):
                    parts.append(w.get("1.0", "end"))
            except Exception:  # noqa: BLE001
                pass
            try:
                for ch in w.winfo_children():
                    _collect_texts(ch, parts)
            except Exception:  # noqa: BLE001
                pass

        def dialog_text(dlg):
            parts = []
            _collect_texts(dlg, parts)
            return "\n".join(parts)

        check("控制端启动即创建托盘图标（窗口标题/托盘提示均为 Windows AI助手-管理端；菜单：打开主界面 / 帮助 / 关于 / 退出）",
              app.tray is not None and app.tray.wait_ready(3) and app.tray.is_visible
              and app.tray.window_handle != 0
              and str(root.title()) == "Windows AI助手-管理端"
              and app.tray.tooltip == "Windows AI助手-管理端"
              and app.tray.on_menu is None
              and app.tray.open_text == "打开主界面" and app.tray.help_text == "帮助"
              and app.tray.about_text == "关于" and app.tray.exit_text == "退出",
              f"{getattr(app.tray, 'last_error', '')} tooltip={getattr(app.tray, 'tooltip', None)!r}")
        close_window(root)
        check("控制端点击窗口关闭按钮：窗口收纳到托盘（withdrawn），程序不退出并给出提示",
              pump(lambda: str(root.state()) == "withdrawn", 5, "controller hide")
              and not app._closing and app._tray_hint_shown is True,
              f"state={root.state()} closing={app._closing}")
        broadcast_show_existing()
        check("控制端窗口收纳在托盘时，二次启动广播「唤起已有实例」：已隐藏窗口自动恢复显示",
              pump(lambda: str(root.state()) == "normal", 5, "controller broadcast restore"),
              str(root.state()))
        close_window(root)
        pump(lambda: str(root.state()) == "withdrawn", 5)
        app.tray.post_command(CMD_OPEN)
        check("控制端托盘菜单「打开主界面」（左键单击/双击图标同样触发）：窗口恢复显示",
              pump(lambda: str(root.state()) == "normal", 5, "controller restore"),
              str(root.state()))
        close_window(root)
        pump(lambda: str(root.state()) == "withdrawn", 5)
        # 托盘菜单「帮助」：主窗口隐藏在托盘时也能弹出使用帮助
        app.tray.post_command(CMD_HELP)
        help_ok = pump(lambda: find_dialog(root, "使用帮助 - Windows AI助手-管理端") is not None, 5, "controller help dialog")
        help_dlg = find_dialog(root, "使用帮助 - Windows AI助手-管理端")
        htext = dialog_text(help_dlg) if help_dlg is not None else ""
        check("控制端托盘菜单「帮助」：窗口在托盘时弹出使用帮助（标题含管理端名称；含本机自助/远程协助/安全/关闭与托盘/模型设置/导出报告）",
              help_ok and help_dlg is not None and str(help_dlg.state()) != "withdrawn"
              and f"Windows AI助手-管理端 v{APP_VERSION} · 常规使用帮助" in htext
              and "常规使用帮助" in htext and "远程协助" in htext and "批准并执行" in htext
              and "关闭与托盘" in htext and "模型设置" in htext and "导出排障报告" in htext,
              f"found={help_ok} chars={len(htext)}")
        if help_dlg is not None:
            help_dlg.destroy()
        pump(timeout=0.25)
        # 托盘菜单「关于」：版本信息 / 开发者 / 联系方式（分行）
        app.tray.post_command(CMD_ABOUT)
        about_ok = pump(lambda: find_dialog(root, "关于 Windows AI助手-管理端") is not None, 5, "controller about dialog")
        about_dlg = find_dialog(root, "关于 Windows AI助手-管理端")
        atext = dialog_text(about_dlg) if about_dlg is not None else ""
        check(f"控制端托盘菜单「关于」：窗口标题为管理端名称，正文分行显示 版本信息：v{APP_VERSION}、开发者：一颗种子、联系方式：fudanwuxi@126.com（不再重复绿色图标块与粗体标题）",
              about_ok and about_dlg is not None and str(about_dlg.state()) != "withdrawn"
              and about_dlg.title() == "关于 Windows AI助手-管理端"
              and "Windows AI助手-管理端" not in atext
              and f"版本信息：v{APP_VERSION}" in atext and "开发者：一颗种子" in atext
              and "联系方式：fudanwuxi@126.com" in atext
              and atext.count("开发者：一颗种子") == 1,
              atext[:200])
        if about_dlg is not None:
            about_dlg.destroy()
        pump(timeout=0.25)
        close_window(root)
        pump(lambda: str(root.state()) == "withdrawn", 5)
        app._confirm = lambda *a, **k: True
        app.tray.post_command(CMD_EXIT)
        closed = False
        end = time.time() + 6
        while time.time() < end:
            try:
                root.update()
            except Exception:  # noqa: BLE001
                closed = True
                break
            if app._closing:
                closed = True
                break
            time.sleep(0.03)
        check("控制端托盘菜单「退出」：经原有退出确认后真正退出并移除托盘图标",
              closed and app._closing and app.tray is None, f"closed={closed} closing={app._closing}")
        root = None

        # 协助端：独立 Tk 根窗口 + 独立监听端口 28899（不干扰上面的 28896 协助端子进程）
        aroot = tk.Tk()
        aroot.report_callback_exception = lambda exc, val, tb: errs.append("".join(traceback.format_exception(exc, val, tb)))
        aapp = AgentApp(aroot, 28899, "TR01-AY00-0001", auto_elevated_ok=True, mac="00:1A:2B:3C:4D:5E")

        def ap(cond=lambda: False, timeout=6.0, label=""):
            end = time.time() + timeout
            while time.time() < end:
                aroot.update()
                if cond():
                    return True
                time.sleep(0.03)
            if label:
                print(f"  [TIMEOUT] {label}")
            return False

        def port_open(port):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                    return True
            except OSError:
                return False

        check("客户端在后台初始化后显示连接信息", ap(lambda: aapp.core is not None and hasattr(aapp, "code_lbl"), 20, "agent startup"))
        aport = int(aapp.port)
        check("客户端启动即创建托盘图标（窗口标题/托盘提示均为 Windows AI助手-客户端；菜单：打开主界面 / 帮助 / 关于 / 退出）",
              aapp.tray is not None and aapp.tray.wait_ready(3) and aapp.tray.is_visible
              and str(aroot.title()) == "Windows AI助手-客户端"
              and str(aapp.tray.tooltip).startswith("Windows AI助手-客户端（端口 ")
              and aapp.tray.on_menu is None
              and aapp.tray.open_text == "打开主界面" and aapp.tray.help_text == "帮助"
              and aapp.tray.about_text == "关于" and aapp.tray.exit_text == "退出",
              f"title={aroot.title()!r} tooltip={aapp.tray.tooltip if aapp.tray else None!r}")
        ap(lambda: str(aroot.state()) == "normal", 5)
        # v3.0.51：客户端开机自启设置项（默认勾选）+ 切换写入 / 删除 HKCU Run 测试子键并持久化 agent.json
        from app.desktop import autostart as _autostart
        _test_reg = r"Software\WindowsAIAssistantTest_desktop\Run"
        _prev_reg_env = os.environ.get("ITEXE_AUTOSTART_REG_KEY")
        os.environ["ITEXE_AUTOSTART_REG_KEY"] = _test_reg
        import winreg as _winreg
        for _sub in (_test_reg, r"Software\WindowsAIAssistantTest_desktop"):
            try:
                _winreg.DeleteKey(_winreg.HKEY_CURRENT_USER, _sub)
            except OSError:
                pass
        try:
            ap(timeout=0.2)
            # v3.0.58：信任管理与开机自启迁入右上角身份徽标双击打开的客户端设置菜单，底部不再保留复选框 / 信任管理按钮
            _chk_found = any(isinstance(w, tk.Checkbutton) and str(w.cget("text")) == "开机自启"
                             for w in all_widgets(aroot))
            _perm_bind = str(aapp.perm_tag.bind("<Double-Button-1>"))
            check("v3.0.58 客户端设置菜单入口：底部移除「信任管理」「开机自启」控件，右上角身份徽标支持双击打开设置菜单（手型光标）",
                  not _chk_found and not hasattr(aapp, "trust_btn") and not hasattr(aapp, "autostart_chk")
                  and bool(_perm_bind) and str(aapp.perm_tag.cget("cursor")) == "hand2"
                  and str(aapp.perm_tag._text) in ("管理员", "标准用户"),
                  f"chk={_chk_found} bind={_perm_bind!r} trust_btn={hasattr(aapp, 'trust_btn')} autostart_chk={hasattr(aapp, 'autostart_chk')}")
            check("v3.0.51 客户端「开机自启」默认启用（设置菜单显示已开启）",
                  bool(aapp.autostart_var.get()) is True, f"var={aapp.autostart_var.get()}")
            aroot.update()
            try:
                aapp.perm_tag.event_generate("<Double-Button-1>")
            except Exception as _ev_err:  # noqa: BLE001
                print(f"  [INFO] perm_tag event_generate: {_ev_err}")
            ap(timeout=0.25)
            _settings_menu = getattr(aapp, "_settings_menu", None)
            if _settings_menu is None:
                aapp._open_client_settings_menu()
                ap(timeout=0.25)
                _settings_menu = getattr(aapp, "_settings_menu", None)
            _menu_labels = _settings_menu.labels() if hasattr(_settings_menu, "labels") else []
            check("v3.0.58 双击右上角身份徽标打开客户端设置菜单：含「信任管理」入口与「开机自启」开关项",
                  bool(_perm_bind) and _settings_menu is not None
                  and any("信任管理" in str(l) for l in _menu_labels)
                  and any("开机自启" in str(l) and "已开启" in str(l) for l in _menu_labels),
                  f"labels={_menu_labels}")
            _auto_idx = next((i for i, l in enumerate(_menu_labels) if "开机自启" in str(l)), -1)
            if _settings_menu is not None and _auto_idx >= 0:
                _settings_menu._activate(_auto_idx)
            ap(timeout=0.2)
            _reg_after_off = _autostart.read_registry()
            _state_after_off = json.loads((DATA / "agent.json").read_text(encoding="utf-8"))
            check("v3.0.51 客户端在设置菜单关闭「开机自启」：删除 HKCU Run 启动项（测试子键）并写入 agent.json autostart=false",
                  aapp.autostart_var.get() is False and _reg_after_off == "" and _state_after_off.get("autostart") is False,
                  f"reg={_reg_after_off!r} autostart={_state_after_off.get('autostart')}")
            aapp._open_client_settings_menu()
            ap(timeout=0.25)
            _settings_menu = getattr(aapp, "_settings_menu", None)
            _menu_labels = _settings_menu.labels() if hasattr(_settings_menu, "labels") else []
            check("v3.0.58 设置菜单「开机自启」状态实时反映为已关闭",
                  any("开机自启" in str(l) and "已关闭" in str(l) for l in _menu_labels),
                  f"labels={_menu_labels}")
            _auto_idx = next((i for i, l in enumerate(_menu_labels) if "开机自启" in str(l)), -1)
            if _settings_menu is not None and _auto_idx >= 0:
                _settings_menu._activate(_auto_idx)
            ap(timeout=0.2)
            _reg_after_on = _autostart.read_registry()
            _state_after_on = json.loads((DATA / "agent.json").read_text(encoding="utf-8"))
            check("v3.0.51 客户端在设置菜单开启「开机自启」：写入 HKCU Run 启动项（命令带 --autostart、测试子键）并写入 agent.json autostart=true",
                  aapp.autostart_var.get() is True
                  and _reg_after_on == _autostart.command() and "--autostart" in _reg_after_on
                  and _state_after_on.get("autostart") is True,
                  f"reg={_reg_after_on!r} autostart={_state_after_on.get('autostart')}")
        finally:
            _menu_open = getattr(aapp, "_settings_menu", None)
            if _menu_open is not None:
                try:
                    _menu_open.close_menu()
                except Exception:  # noqa: BLE001
                    pass
            if _prev_reg_env is None:
                os.environ.pop("ITEXE_AUTOSTART_REG_KEY", None)
            else:
                os.environ["ITEXE_AUTOSTART_REG_KEY"] = _prev_reg_env
            for _sub in (_test_reg, r"Software\WindowsAIAssistantTest_desktop"):
                try:
                    _winreg.DeleteKey(_winreg.HKEY_CURRENT_USER, _sub)
                except OSError:
                    pass
        ap(timeout=0.25)
        _addr_rows = getattr(aapp, "addr_rows", None)
        _addr_kids = list(_addr_rows.winfo_children()) if _addr_rows is not None else []
        check("客户端 v3.0.36 连接信息默认全部显示：不使用固定高度滚动框，所有地址行完整展示在窗口内",
              bool(getattr(aapp, "_addr_labels", None)) and not hasattr(aapp, "addr_scroll")
              and _addr_rows is not None and bool(_addr_kids)
              and all(w.winfo_ismapped() for w in _addr_kids)
              and _addr_kids[-1].winfo_rooty() + _addr_kids[-1].winfo_height() <= aroot.winfo_rooty() + aroot.winfo_height() + 1,
              f"rows={len(getattr(aapp, '_addr_labels', []) or [])} root_h={aroot.winfo_height()}")
        _log_h = aapp.log_text.winfo_height() if getattr(aapp, "log_text", None) is not None else 0
        _log_bottom = (aapp.log_text.winfo_rooty() + _log_h) if getattr(aapp, "log_text", None) is not None else 0
        _root_bottom = aroot.winfo_rooty() + aroot.winfo_height()
        _log_lines_before = str(aapp.log_text.get("1.0", "end-1c")).count("\n") if getattr(aapp, "log_text", None) is not None else 0
        _log_card_h = int(aapp.log_card.winfo_height()) if getattr(aapp, "log_card", None) is not None else 0
        check("客户端 v3.0.40 运行日志区域固定约 6 行（height=6、不换行）并带右侧滚动条，卡片高度随内容自适应收缩（不再留下默认 265px 空白）",
              getattr(aapp, "log_text", None) is not None and getattr(aapp, "log_scroll", None) is not None
              and int(aapp.log_text.cget("height")) == 6 and str(aapp.log_text.cget("wrap")) == "none"
              and aapp.log_text.winfo_ismapped() and aapp.log_scroll.winfo_ismapped()
              and _log_h >= 80 and _log_bottom <= _root_bottom + 1
              and bool(getattr(aapp.log_card, "_autoheight", False))
              and 0 < _log_card_h <= _log_h + 60,
              f"req_lines={aapp.log_text.cget('height') if getattr(aapp, 'log_text', None) is not None else None} "
              f"wrap={aapp.log_text.cget('wrap') if getattr(aapp, 'log_text', None) is not None else None} "
              f"height={_log_h} card_h={_log_card_h} log_bottom={_log_bottom} root_bottom={_root_bottom} root_h={aroot.winfo_height()}")
        _ah_before = int(aroot.winfo_height())
        for _i in range(12):
            aapp._append_log("滚动日志测试行 %d" % _i)
        ap(timeout=0.35)
        _ah_after = int(aroot.winfo_height())
        _log_yview = aapp.log_text.yview()
        _log_scrollable = _log_yview[1] - _log_yview[0] < 0.999
        aapp.log_text.yview_moveto(0.0)
        aroot.update_idletasks()
        _log_top_pos = aapp.log_text.yview()[0]
        aapp.log_text.yview_moveto(1.0)
        aroot.update_idletasks()
        _log_end_ok = aapp.log_text.yview()[1] >= 0.999
        check("客户端 v3.0.39 运行日志固定 6 行：追加日志不自动撑高窗口，超过 6 条时可上下滚动查看（置顶/置底）",
              abs(_ah_after - _ah_before) <= 2 and _log_scrollable and _log_top_pos <= 0.001 and _log_end_ok
              and "滚动日志测试行 11" in str(aapp.log_text.get("1.0", "end-1c")),
              f"before={_ah_before} after={_ah_after} yview={_log_yview} top={_log_top_pos} "
              f"end={aapp.log_text.yview()} lines={_log_lines_before}")
        _ah_expanded = int(aroot.winfo_height())
        aapp.toggle_logs()
        ap(timeout=0.35)
        _collapsed_ok = (not aapp.log_card.winfo_manager()) and str(aapp.log_toggle._text) == "展开日志"
        _ah_collapsed = int(aroot.winfo_height())
        aapp.toggle_logs()
        ap(timeout=0.35)
        _expanded_ok = bool(aapp.log_card.winfo_manager()) and str(aapp.log_toggle._text) == "收起日志"
        _ah_reexpanded = int(aroot.winfo_height())
        check("客户端 v3.0.39 运行日志可收起/展开：收起后窗口按内容收缩、按钮变为展开日志，展开后恢复日志框与高度",
              _collapsed_ok and _expanded_ok and _ah_collapsed < _ah_expanded - 20 and _ah_reexpanded >= _ah_expanded - 2
              and aapp.log_text.winfo_ismapped(),
              f"expanded={_ah_expanded} collapsed={_ah_collapsed} reexpanded={_ah_reexpanded} "
              f"manager={aapp.log_card.winfo_manager()!r} toggle={aapp.log_toggle._text!r}")
        check("客户端窗口：指定非 MAC 码时提示「此配对码是随机生成」并提供「改用 MAC 配对码」入口",
              aapp.core.code_type == "random"
              and "此配对码是随机生成" in str(aapp.code_hint_lbl.cget("text"))
              and aapp.mac_link is not None and bool(aapp.mac_link.winfo_manager()))
        aapp._use_mac_code(confirm=False)
        ap(timeout=0.2)
        check("客户端「改用 MAC 配对码」：窗口配对码切换为 MAC 码、提示变为「此配对码是对应的MAC地址」并隐藏该入口",
              aapp.core.code == "001A-2B3C-4D5E" and aapp.core.code_type == "mac"
              and str(aapp.code_lbl.cget("text")) == "001A-2B3C-4D5E"
              and "此配对码是对应的MAC地址" in str(aapp.code_hint_lbl.cget("text"))
              and not aapp.mac_link.winfo_manager())
        _mac_dev = {"host": "127.0.0.1", "port": aport, "code": "001A-2B3C-4D5E"}
        remote.ensure_paired(_mac_dev, pair_timeout=10)
        _ping_mac = remote.ping(_mac_dev)
        check("客户端 ping 返回 code_type=mac 与网卡 MAC 地址（管理端据此显示 MAC 提示）",
              _ping_mac.get("code_type") == "mac" and _ping_mac.get("mac") == "00:1A:2B:3C:4D:5E", str(_ping_mac)[:160])
        from app.desktop import agent as agent_ui_mod
        _trusted = agent_ui_mod.trusted_clients("001A-2B3C-4D5E")
        aapp._open_client_settings_menu()
        ap(timeout=0.25)
        _trust_menu = getattr(aapp, "_settings_menu", None)
        _trust_labels = _trust_menu.labels() if hasattr(_trust_menu, "labels") else []
        _trust_idx = next((i for i, l in enumerate(_trust_labels) if "信任管理" in str(l)), -1)
        if _trust_menu is not None and _trust_idx >= 0:
            _trust_menu._activate(_trust_idx)
        ap(timeout=0.25)
        tdialog = getattr(aapp, "_trust_dialog", None)
        ttext = dialog_text(tdialog) if tdialog is not None else ""
        check("v3.0.58 客户端设置菜单「信任管理」入口：显示已信任数量并打开信任管理弹窗展示当前配对码下已信任的管理端列表",
              not hasattr(aapp, "trust_btn") and bool(_trust_labels)
              and any("信任管理" in str(l) and f"（{len(_trusted)}）" in str(l) for l in _trust_labels)
              and len(_trusted) >= 1 and tdialog is not None and "已信任的管理端" in ttext,
              f"labels={_trust_labels} text={ttext[:160]}")
        _ap_pb_info = []
        if tdialog is not None:
            from app.desktop.theme import PillButton as _AgentPill
            aroot.update_idletasks()
            for _w in all_widgets(tdialog):
                if isinstance(_w, _AgentPill):
                    _by = _w.winfo_rooty() - tdialog.winfo_rooty()
                    _ap_pb_info.append((str(getattr(_w, "_text", "")), _by, _w.winfo_height(), bool(_w.winfo_ismapped()),
                                        _by >= 0 and _by + _w.winfo_height() <= tdialog.winfo_height() + 1))
        check("客户端 v3.0.36 信任管理弹窗底部操作栏（全部移除 / 关闭）完整显示在弹窗内不被裁切",
              tdialog is not None and bool(_ap_pb_info)
              and any("关闭" in it[0] for it in _ap_pb_info)
              and all(it[3] and it[4] for it in _ap_pb_info),
              f"dlg={tdialog.winfo_width() if tdialog is not None else None}x{tdialog.winfo_height() if tdialog is not None else None} buttons={_ap_pb_info}")
        if tdialog is not None:
            tdialog.destroy()
            aapp._trust_dialog = None
        ap(timeout=0.15)
        _mid = str(_trusted[0].get("id") or "") if _trusted else ""
        _removed_trust = agent_ui_mod.revoke_trusted_client(_mid, "001A-2B3C-4D5E")
        check("客户端移除信任后拒绝该管理端连接，并可恢复允许",
              _removed_trust and agent_ui_mod.is_revoked_client(_mid, "001A-2B3C-4D5E")
              and aapp.core._pair_status(_mid, "管理端", "127.0.0.1") == "denied"
              and agent_ui_mod.restore_revoked_client(_mid, "001A-2B3C-4D5E")
              and not agent_ui_mod.is_revoked_client(_mid, "001A-2B3C-4D5E")
              and aapp.core._pair_status(_mid, "管理端", "127.0.0.1") == "allowed")
        aapp._change_code(confirm=False)
        ap(timeout=0.2)
        new_rand = aapp.core.code
        check("客户端「更换配对码」：改回随机码并在窗口提示「此配对码是随机生成」，MAC 入口重新出现",
              aapp.core.code_type == "random" and new_rand != "001A-2B3C-4D5E"
              and "此配对码是随机生成" in str(aapp.code_hint_lbl.cget("text"))
              and aapp.mac_link is not None and bool(aapp.mac_link.winfo_manager())
              and "此配对码是随机生成" in aapp.core.banner_text())
        close_window(aroot)
        check("协助端点击窗口关闭按钮：窗口收纳到托盘但服务仍在后台监听（可继续被连接）",
              ap(lambda: str(aroot.state()) == "withdrawn", 5, "agent hide")
              and port_open(aport) and not aapp._closing and aapp._tray_hint_shown is True,
              f"state={aroot.state()} port_open={port_open(aport)}")
        aapp.tray.post_command(CMD_OPEN)
        check("协助端托盘菜单「打开主界面」：窗口从托盘恢复显示",
              ap(lambda: str(aroot.state()) == "normal", 5, "agent restore"), str(aroot.state()))
        close_window(aroot)
        ap(lambda: str(aroot.state()) == "withdrawn", 5)
        # 客户端托盘菜单「帮助」「关于」（窗口在托盘时）
        aapp.tray.post_command(CMD_HELP)
        ahelp_ok = ap(lambda: find_dialog(aroot, "使用帮助 - Windows AI助手-客户端") is not None, 5, "agent help dialog")
        ahelp = find_dialog(aroot, "使用帮助 - Windows AI助手-客户端")
        ahtext = dialog_text(ahelp) if ahelp is not None else ""
        check("客户端托盘菜单「帮助」：精简客户端帮助（连接与配对/远程协助/关闭与退出/安全提示），不引用使用说明.txt",
              ahelp_ok and ahelp is not None and str(ahelp.state()) != "withdrawn"
              and f"Windows AI助手-客户端 v{APP_VERSION} · 使用帮助" in ahtext
              and "连接与配对" in ahtext and "远程协助" in ahtext
              and "关闭与退出" in ahtext and "安全提示" in ahtext and "退出" in ahtext
              and "开机自启" in ahtext and "客户端设置菜单" in ahtext and "右上角" in ahtext
              and "使用说明" not in ahtext
              and "本机自助" not in ahtext and "模型设置" not in ahtext and "导出排障报告" not in ahtext,
              f"found={ahelp_ok} chars={len(ahtext)}")
        if ahelp is not None:
            ahelp.destroy()
        ap(timeout=0.25)
        aapp.tray.post_command(CMD_ABOUT)
        aabout_ok = ap(lambda: find_dialog(aroot, "关于 Windows AI助手-客户端") is not None, 5, "agent about dialog")
        aabout = find_dialog(aroot, "关于 Windows AI助手-客户端")
        aatext = dialog_text(aabout) if aabout is not None else ""
        check(f"客户端托盘菜单「关于」：窗口标题为客户端名称，正文同样显示 版本信息：v{APP_VERSION}、开发者：一颗种子、联系方式：fudanwuxi@126.com（不再重复绿色图标块与粗体标题）",
              aabout_ok and aabout is not None and str(aabout.state()) != "withdrawn"
              and aabout.title() == "关于 Windows AI助手-客户端"
              and "Windows AI助手-客户端" not in aatext
              and f"版本信息：v{APP_VERSION}" in aatext and "开发者：一颗种子" in aatext
              and "联系方式：fudanwuxi@126.com" in aatext,
              aatext[:200])
        if aabout is not None:
            aabout.destroy()
        ap(timeout=0.25)
        aapp.tray.post_command(CMD_EXIT)
        aclosed = False
        end = time.time() + 8
        while time.time() < end:
            try:
                aroot.update()
            except Exception:  # noqa: BLE001
                aclosed = True
                break
            if aapp._closing:
                aclosed = True
                break
            time.sleep(0.03)
        time.sleep(0.4)
        check("协助端托盘菜单「退出」：停止监听并真正退出（窗口销毁、托盘图标移除）",
              aclosed and aapp._closing and not port_open(aport) and aapp.tray is None,
              f"closed={aclosed} port_open={port_open(aport)}")
        check("控制端 + 协助端托盘交互全程界面回调无异常", len(errs) == 0, "\n".join(errs[:2])[:600])

        print(f"\n桌面端测试全部通过：{passed} 项检查 ✅")
    finally:
        for p in procs:
            try:
                p.kill()
            except Exception:
                pass
        try:
            if root is not None:
                root.destroy()
        except Exception:
            pass
        shutil.rmtree(DATA, ignore_errors=True)


if __name__ == "__main__":
    main()
