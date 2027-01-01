"""测试用假 ssh 客户端：不发起真实网络连接，仅模拟 OpenSSH 的命令行交互行为。

- 解析 ssh 风格参数（-p / -l / -o / -i / user@host），打印带 ANSI 颜色的连接横幅与提示符；
- 逐行读取输入：exit/quit 退出；clear 清屏；其余命令回显为 GOT:<命令>；
- --password <口令>：先输出 "demo@host's password: "，用于验证 SSH 终端的密码自动应答。
"""
from __future__ import annotations

import sys
import textwrap
import threading
import time


def _parse(args: list[str]) -> dict:
    out = {"host": "", "user": "", "port": "22", "password": "", "key": ""}
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-p", "-l", "-i") and i + 1 < len(args):
            val = args[i + 1]
            if a == "-p":
                out["port"] = val
            elif a == "-l":
                out["user"] = val
            else:
                out["key"] = val
            i += 2
            continue
        if a == "-o" and i + 1 < len(args):
            i += 2
            continue
        if a == "--password" and i + 1 < len(args):
            out["password"] = args[i + 1]
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        out["host"] = a
        i += 1
    if "@" in out["host"] and not out["user"]:
        out["user"], out["host"] = out["host"].split("@", 1)
    return out


def main() -> int:
    try:
        import signal
        signal.signal(signal.SIGINT, lambda *_args: None)
    except Exception:  # noqa: BLE001
        pass
    opts = _parse(sys.argv[1:])
    host = opts["host"] or "127.0.0.1"
    user = opts["user"] or "demo"
    target = f"{user}@{host}"
    if opts["password"]:
        sys.stdout.write("demo@host's password: ")
        sys.stdout.flush()
        line = sys.stdin.readline()
        if not line:
            return 255
        if line.rstrip("\r\n") != opts["password"]:
            print("\r\nPermission denied, please try again.", flush=True)
            return 255
        print("")
        print("\x1b[32mLOGIN-OK\x1b[0m", flush=True)
    print(f"\x1b[1;32mConnected\x1b[0m to {target} (port {opts['port']})", flush=True)
    sys.stdout.write("fake$ ")
    sys.stdout.flush()
    while True:
        line = sys.stdin.readline()
        if not line:
            return 0
        cmd = line.rstrip("\r\n").replace("\x03", "")
        if cmd in ("exit", "quit"):
            print("BYE", flush=True)
            return 0
        if cmd == "clear":
            sys.stdout.write("\x1b[2J\x1b[H")
            sys.stdout.write("fake$ ")
            sys.stdout.flush()
            continue
        if cmd.startswith("echo "):
            print(cmd[5:], flush=True)
        elif cmd.startswith("sleep "):
            try:
                time.sleep(max(0.0, min(30.0, float(cmd.split(None, 1)[1]))))
            except Exception:
                pass
        elif cmd.strip() in ("command -v rz", "which rz"):
            pass  # 模拟未安装 rz
        elif "install -y rz" in cmd:
            print("INSTALL-RZ-OK", flush=True)
        elif cmd == "slowprint":
            for _part in ("SLOW-1", "SLOW-2", "SLOW-3"):
                print(_part, flush=True)
                time.sleep(0.35)
        elif cmd.startswith("ttyecho-test"):
            # 模拟真实 TTY/readline 的长命令折行回显（空格边界丢空格）+ 命令运行中输入回显提前插队：
            # run_command 的捕获结果里不得残留回显折行片段或 echo __EExxxxxx__ / __EExxxxxx__
            for _ln in textwrap.wrap("fake$ " + cmd, width=40, drop_whitespace=True,
                                     break_long_words=True, break_on_hyphens=False):
                print(_ln, flush=True)
            _got = {}

            def _read_ahead():
                try:
                    _got["line"] = sys.stdin.readline()
                except Exception:  # noqa: BLE001
                    _got["line"] = ""

            _th = threading.Thread(target=_read_ahead, daemon=True)
            _th.start()
            time.sleep(0.25)
            _th.join(1.5)
            _endline = str(_got.get("line") or "").strip()
            if _endline:
                print(_endline, flush=True)  # TTY 输入回显（命令尚未结束时提前出现）
            print("TTY-OUT-1", flush=True)
            print("TTY-OUT-2", flush=True)
            time.sleep(0.35)
            if _endline.startswith("echo "):
                print(_endline[5:].strip(), flush=True)
        elif cmd == "wide":
            print("\x1b[36m中文宽字符 OK\x1b[0m", flush=True)
        elif cmd == "color":
            print("\x1b[31mRED\x1b[0m \x1b[48;5;24mBG\x1b[0m \x1b[1;4mBOLD-UNDER\x1b[0m", flush=True)
        elif cmd:
            print(f"\x1b[36mGOT:{cmd}\x1b[0m", flush=True)
        sys.stdout.write("fake$ ")
        sys.stdout.flush()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
