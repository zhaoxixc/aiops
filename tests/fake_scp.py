"""测试用假 scp 客户端：不发起真实网络连接，在本地目录之间模拟远端文件的收发。

环境变量：
- ITEXE_FAKE_SCP_ROOT  远端根目录（映射 `user@host:/绝对路径`；`/` 对应此目录）
- ITEXE_FAKE_SCP_HOME  远端家目录（映射 `user@host:.` 或相对路径；默认等于 ROOT/home）
- ITEXE_FAKE_SCP_LOG   调用日志文件（JSON 行），用于断言参数（如 -P / -i / BatchMode / 密码不在 argv）
- ITEXE_FAKE_SCP_PASSWORD 设置后先输出 "demo@host's password: " 并从标准输入校验口令
- ITEXE_FAKE_SCP_HOSTKEY=1 设置后先询问 (yes/no/[fingerprint])? 并校验输入 yes
- ITEXE_FAKE_SCP_SLEEP  传输前等待秒数（用于测试取消）
- ITEXE_FAKE_SCP_FAIL=1 输出权限错误并以退出码 1 结束
- ITEXE_FAKE_SCP_FAIL_AFTER=N 成功传输 N 个源项目后输出权限错误并以退出码 1 结束（用于测试续传）
- ITEXE_FAKE_SCP_PROGRESS=1 每个文件输出 0% / 50% / 100% 多条进度行（用于测试进度解析）
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path


def _parse(args: list[str]) -> dict:
    opts = {"port": "22", "key": "", "recursive": False, "options": [], "pos": []}
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-P", "-i") and i + 1 < len(args):
            if a == "-P":
                opts["port"] = args[i + 1]
            else:
                opts["key"] = args[i + 1]
            i += 2
            continue
        if a in ("-o", "-c", "-l", "-S", "-F") and i + 1 < len(args):
            if a == "-o":
                opts["options"].append(args[i + 1])
            i += 2
            continue
        if a == "-r":
            opts["recursive"] = True
            i += 1
            continue
        if a.startswith("-"):
            i += 1
            continue
        opts["pos"].append(a)
        i += 1
    return opts


def _split_spec(spec: str):
    """判断参数是否远端 spec（user@host:path），返回 (True, path) 或 (False, '')。"""
    if ":" not in spec:
        return False, ""
    head, path = spec.split(":", 1)
    # Windows 盘符（C:\...）不是远端 spec
    if len(head) == 1 and head.isalpha():
        return False, ""
    if "\\" in head or "/" in head:
        return False, ""
    return True, path


def _remote_path(root: Path, home: Path, path: str) -> Path:
    raw = str(path or ".").strip()
    if raw in ("", ".", "~", "~/", "~"):
        return home
    if raw.startswith("~/"):
        return home / raw[2:]
    if raw.startswith("/"):
        return root / raw.lstrip("/")
    return home / raw


def _copy_item(src: Path, dest_dir: Path, recursive: bool) -> None:
    if src.is_dir():
        if not recursive:
            raise RuntimeError("不是普通文件: %s" % src.name)
        target = dest_dir / src.name
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(src, target)
    else:
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest_dir / src.name)


def _fmt_rate(n: int) -> str:
    if n >= 1024 * 1024:
        return "%.1fMB" % (n / 1048576.0)
    if n >= 1024:
        return "%.1fKB" % (n / 1024.0)
    return "%dB" % max(0, int(n))


def _emit_done(name: str, src: Path) -> None:
    """输出 100% 进度行；ITEXE_FAKE_SCP_PROGRESS=1 时先输出 0% / 50% 中间进度。"""
    try:
        size = int(src.stat().st_size) if src.is_file() else 0
    except Exception:
        size = 0
    if os.environ.get("ITEXE_FAKE_SCP_PROGRESS") == "1" and size > 0:
        half = size // 2
        sys.stdout.write("%s     0%%   %s   %s/s   00:02\r\n" % (name, _fmt_rate(1), _fmt_rate(max(1, size))))
        sys.stdout.flush()
        sys.stdout.write("%s    50%%   %s   %s/s   00:01\r\n" % (name, _fmt_rate(half), _fmt_rate(max(1, size))))
        sys.stdout.flush()
        sys.stdout.write("%s   100%%   %s   %s/s   00:00\r\n" % (name, _fmt_rate(size), _fmt_rate(max(1, size))))
    else:
        sys.stdout.write("%s    100%%   0   0.0KB/s   00:00\r\n" % name)
    sys.stdout.flush()


def main() -> int:
    args = sys.argv[1:]
    opts = _parse(args)
    root = Path(os.environ.get("ITEXE_FAKE_SCP_ROOT") or (Path.cwd() / "fake_scp_root")).resolve()
    home = Path(os.environ.get("ITEXE_FAKE_SCP_HOME") or (root / "home")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    log_path = os.environ.get("ITEXE_FAKE_SCP_LOG") or ""
    if log_path:
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"argv": args, "port": opts["port"], "key": opts["key"],
                                     "recursive": opts["recursive"], "options": opts["options"]},
                                    ensure_ascii=False) + "\n")
        except Exception:
            pass

    if os.environ.get("ITEXE_FAKE_SCP_HOSTKEY") == "1":
        sys.stdout.write("The authenticity of host 'demo-host' can't be established.\r\n"
                         "ED25519 key fingerprint is SHA256:fakefingerprint.\r\n"
                         "Are you sure you want to continue connecting (yes/no/[fingerprint])? ")
        sys.stdout.flush()
        ans = sys.stdin.readline().strip()
        if ans != "yes":
            sys.stdout.write("Host key verification failed.\r\n")
            sys.stdout.flush()
            return 255
        sys.stdout.write("Warning: Permanently added 'demo-host' to the list of known hosts.\r\n")
        sys.stdout.flush()

    want_pw = os.environ.get("ITEXE_FAKE_SCP_PASSWORD")
    if want_pw:
        sys.stdout.write("demo@demo-host's password: ")
        sys.stdout.flush()
        line = sys.stdin.readline()
        if not line:
            return 255
        if line.rstrip("\r\n") != want_pw:
            sys.stdout.write("\r\nPermission denied, please try again.\r\n")
            sys.stdout.flush()
            return 255
        sys.stdout.write("\r\n")

    if os.environ.get("ITEXE_FAKE_SCP_SLEEP"):
        try:
            time.sleep(max(0.0, min(60.0, float(os.environ.get("ITEXE_FAKE_SCP_SLEEP") or "0"))))
        except Exception:
            pass

    if os.environ.get("ITEXE_FAKE_SCP_FAIL") == "1":
        sys.stdout.write("scp: /remote/path: Permission denied\r\n")
        sys.stdout.flush()
        return 1

    pos = opts["pos"]
    if len(pos) < 2:
        sys.stdout.write("usage: scp [options] source ... target\r\n")
        sys.stdout.flush()
        return 1
    sources, target = pos[:-1], pos[-1]
    is_remote, target_path = _split_spec(target)
    try:
        fail_after = int(os.environ.get("ITEXE_FAKE_SCP_FAIL_AFTER") or "-1")
    except Exception:
        fail_after = -1
    done_count = 0
    try:
        if is_remote:
            # 上传：本地文件 -> 远端目录
            remote_dir = _remote_path(root, home, target_path)
            remote_dir.mkdir(parents=True, exist_ok=True)
            for src_spec in sources:
                if fail_after >= 0 and done_count >= fail_after:
                    sys.stdout.write("scp: /remote/path: Permission denied\r\n")
                    sys.stdout.flush()
                    return 1
                src_remote, src_path = _split_spec(src_spec)
                src = _remote_path(root, home, src_path) if src_remote else Path(src_spec)
                if not src.exists():
                    sys.stdout.write("scp: %s: No such file or directory\r\n" % src_spec)
                    sys.stdout.flush()
                    return 1
                _copy_item(src, remote_dir, opts["recursive"])
                _emit_done(Path(src_spec).name, src)
                done_count += 1
        else:
            # 下载：远端文件/目录 -> 本地目录
            local_dir = Path(target)
            local_dir.mkdir(parents=True, exist_ok=True)
            for src_spec in sources:
                if fail_after >= 0 and done_count >= fail_after:
                    sys.stdout.write("scp: /remote/path: Permission denied\r\n")
                    sys.stdout.flush()
                    return 1
                src_remote, src_path = _split_spec(src_spec)
                src = _remote_path(root, home, src_path) if src_remote else Path(src_spec)
                if not src.exists():
                    sys.stdout.write("scp: %s: No such file or directory\r\n" % src_spec)
                    sys.stdout.flush()
                    return 1
                _copy_item(src, local_dir, opts["recursive"] or src.is_dir())
                _emit_done(src.name, src)
                done_count += 1
    except Exception as exc:  # noqa: BLE001
        sys.stdout.write("scp: %s\r\n" % exc)
        sys.stdout.flush()
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
