"""通用小工具：路径、JSON 存取、时间与 ID。"""
from __future__ import annotations

import hashlib
import json
import os
import random
import socket
import string
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

# 是否以 PyInstaller 打包后的 exe 运行（onefile 模式资源解压在 sys._MEIPASS）
FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"


def _resolve_data_dir() -> Path:
    """可写数据目录（配置/备份/记录）：
    - 环境变量 ITEXE_DATA_DIR 优先；
    - exe 便携模式：优先 exe 同目录下的 data/（绿色免安装）；该目录不可写时退回 %LOCALAPPDATA%\\Windows AI助手\\data；
    - 源码运行：项目根目录 data/。
    """
    env = os.environ.get("ITEXE_DATA_DIR")
    if env:
        return Path(env)
    if not FROZEN:
        return BASE_DIR / "data"
    exe_dir = Path(sys.executable).resolve().parent
    # The directory-mode portable package keeps both executables in sibling
    # directories and their configuration in one shared data directory.
    if exe_dir.name == Path(sys.executable).stem and (exe_dir.parent / ".itexe-fast").is_file():
        exe_dir = exe_dir.parent
    candidate = exe_dir / "data"
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return candidate
    except Exception:
        local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Windows AI助手" / "data"
        local.mkdir(parents=True, exist_ok=True)
        return local


DATA_DIR = _resolve_data_dir()
BACKUP_DIR = DATA_DIR / "backups"
TMP_DIR = DATA_DIR / "tmp"
# AI 截屏与远程图片读取后保存在本机的图片目录（方便用户打开 / 在报告中定位）
SCREENSHOT_DIR = DATA_DIR / "screenshots"
# 一键体检「收集主机信息」保存的报告目录（始终保存在管理端电脑）
HOSTINFO_DIR = DATA_DIR / "hostinfo"

for _d in (DATA_DIR, BACKUP_DIR, TMP_DIR, SCREENSHOT_DIR, HOSTINFO_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_file_lock = threading.RLock()


def local_ipv4() -> str:
    """本机默认出站网卡 IPv4（UDP connect 不发包）；失败时回退主机名解析或 127.0.0.1。"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("10.255.255.255", 1))
            ip = str(sock.getsockname()[0] or "").strip()
            if ip and not ip.startswith("127."):
                return ip
        finally:
            sock.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0] or "").strip()
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_tag() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def new_id(prefix: str = "id") -> str:
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    return f"{prefix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{suffix}"


RECOVERY_PATH = DATA_DIR / "data_recovery.json"
_recovery_notes_cache: list | None = None
_recovery_notes_sig = None
_recovery_notes_lock = threading.RLock()


def _content_sample_digest(path: Path, size: int) -> bytes:
    """文件内容采样摘要：规避 Windows 时间戳同刻度内同尺寸快速改写导致缓存误命中。"""
    try:
        with open(path, "rb") as handle:
            if size <= 4096:
                return hashlib.sha256(handle.read()).digest()[:16]
            chunks = []
            for offset in (0, max(0, size // 2 - 256), max(0, size - 512)):
                handle.seek(offset)
                chunks.append(handle.read(512))
            return hashlib.sha256(b"".join(chunks)).digest()[:16]
    except OSError:
        return b""


def file_signature(path: Path) -> tuple | None:
    """文件签名（mtime_ns, ctime_ns, size, inode, 内容采样摘要），用于内存缓存失效检测。"""
    try:
        file_path = Path(path)
        st = file_path.stat()
        return (st.st_mtime_ns, st.st_ctime_ns, st.st_size,
                int(getattr(st, "st_ino", 0) or 0), _content_sample_digest(file_path, st.st_size))
    except OSError:
        return None


def _recovery_notes_read_locked() -> list:
    global _recovery_notes_cache, _recovery_notes_sig
    sig = file_signature(RECOVERY_PATH)
    if _recovery_notes_cache is not None and sig == _recovery_notes_sig:
        return _recovery_notes_cache
    try:
        with open(RECOVERY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        notes = data if isinstance(data, list) else []
    except Exception:
        notes = []
    _recovery_notes_cache = notes
    _recovery_notes_sig = sig
    return notes


def record_recovery_note(kind: str, path: Path, detail: str = "") -> None:
    """记录数据文件损坏/隔离事件，供界面提示用户。"""
    global _recovery_notes_cache, _recovery_notes_sig
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    note = {"time": now, "kind": str(kind or "corrupt"), "file": str(Path(path).name), "detail": str(detail or "")[:400]}
    try:
        with _recovery_notes_lock:
            notes = list(_recovery_notes_read_locked())
            notes.append(note)
            notes = notes[-50:]
            RECOVERY_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = RECOVERY_PATH.with_name(RECOVERY_PATH.name + f".{os.getpid()}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(notes, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, RECOVERY_PATH)
            _recovery_notes_cache = notes
            _recovery_notes_sig = file_signature(RECOVERY_PATH)
    except Exception:
        pass


def get_recovery_notes() -> list:
    with _recovery_notes_lock:
        return [dict(x) for x in _recovery_notes_read_locked() if isinstance(x, dict)]


def clear_recovery_notes() -> None:
    global _recovery_notes_cache, _recovery_notes_sig
    try:
        with _recovery_notes_lock:
            RECOVERY_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = RECOVERY_PATH.with_name(RECOVERY_PATH.name + f".{os.getpid()}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("[]")
            os.replace(tmp, RECOVERY_PATH)
            _recovery_notes_cache = []
            _recovery_notes_sig = file_signature(RECOVERY_PATH)
    except Exception:
        pass


def _quarantine_json(path: Path, detail: str = "") -> None:
    """把损坏的 JSON 文件改名保留，避免下一次写入用空数据覆盖原文件。"""
    path = Path(path)
    try:
        if not path.exists() or path.stat().st_size <= 0:
            return
    except OSError:
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = path.with_name(f"{path.name}.corrupt-{stamp}")
    index = 1
    while target.exists():
        target = path.with_name(f"{path.name}.corrupt-{stamp}-{index}")
        index += 1
    try:
        os.replace(path, target)
        record_recovery_note("corrupt", path, f"JSON 解析失败，已隔离为 {target.name} {detail}".strip())
    except OSError:
        pass


def load_json(path: Path, default=None, *, quarantine: bool = False):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        if quarantine:
            _quarantine_json(path, str(exc))
        return default
    except Exception:
        return default


def save_json(path: Path, obj, *, compact: bool = False, sync: bool = True) -> None:
    """原子写入 JSON（先写线程唯一临时文件，sync=True 时 fsync 后再替换）。compact=True 时输出紧凑格式。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock:
        tmp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                if compact:
                    json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
                else:
                    json.dump(obj, f, ensure_ascii=False, indent=2)
                f.flush()
                if sync:
                    try:
                        os.fsync(f.fileno())
                    except OSError:
                        pass
            os.replace(tmp, path)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise


def read_text(path: Path, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return default


def temp_file(suffix: str = ".ps1") -> Path:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="itexe_", suffix=suffix, dir=str(TMP_DIR))
    os.close(fd)
    return Path(name)


def truncate(text: str, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…（已截断，共 {len(text)} 字符）"


def append_rotating_log(path: Path, text: str, max_bytes: int = 2 * 1024 * 1024, backups: int = 3) -> None:
    """追加日志并按大小轮转（超过 max_bytes 时重命名为 .1/.2/.3）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock:
        try:
            if path.exists() and path.stat().st_size + len(text.encode("utf-8")) > max_bytes:
                if backups <= 0:
                    path.write_text("", encoding="utf-8")
                else:
                    oldest = path.with_name(f"{path.name}.{backups}")
                    try:
                        if oldest.exists():
                            oldest.unlink()
                    except OSError:
                        pass
                    for index in range(backups - 1, 0, -1):
                        src = path.with_name(f"{path.name}.{index}")
                        dst = path.with_name(f"{path.name}.{index + 1}")
                        try:
                            if src.exists():
                                os.replace(src, dst)
                        except OSError:
                            pass
                    try:
                        os.replace(path, path.with_name(f"{path.name}.1"))
                    except OSError:
                        pass
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
