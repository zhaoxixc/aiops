"""本地笔记：在数据目录 notes/ 下管理目录与文本笔记。

- 支持 Markdown（.md）及常见文本格式（.txt/.log/.json/.csv/.ini/.yaml/.xml/.py/.js/.ps1 等）；
- v3.0.40 起笔记编辑器支持富文本：正文以「富文本 HTML 片段」保存（首行带 RICH_PREFIX 标记），
  支持加粗、文字颜色、文字背景色、代码块与内嵌图片（data URI）；外部导出的 HTML 为独立文档；
- 所有读写限制在 data/notes 内，拒绝路径穿越、绝对路径与非法 Windows 文件名；
- 文件使用 UTF-8 存储，文本统一为 LF 换行；写入采用临时文件 + 原子替换；
- 零第三方依赖，供 Web（/api/notes/*）、Tk 与原生三端共用。
"""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from .util import DATA_DIR

MAX_NOTE_BYTES = 20 * 1024 * 1024  # 单篇笔记上限 20 MB（内嵌图片需要更大空间）
MAX_SEGMENT_LEN = 80
RICH_PREFIX = "<!-- itexe-notes-rich:v1 -->"  # 富文本笔记内容标记（三端共用，首行固定）
HISTORY_MIN_INTERVAL = 30.0  # 自动保存历史快照的最小间隔（秒）；恢复/重命名等强制快照不受限
MAX_HISTORY_PER_NOTE = 30
MAX_RECENT = 12
MAX_TAGS_PER_NOTE = 12
MAX_TAG_LEN = 20
SEARCH_LIMIT = 100

# 常见文本格式及显示名称（顺序即三端格式下拉框顺序，默认 .md）
NOTE_FORMATS: list[tuple[str, str]] = [
    (".md", "Markdown"),
    (".markdown", "Markdown"),
    (".txt", "纯文本"),
    (".log", "日志"),
    (".json", "JSON"),
    (".csv", "CSV 表格"),
    (".tsv", "TSV 表格"),
    (".xml", "XML"),
    (".yaml", "YAML"),
    (".yml", "YAML"),
    (".ini", "INI 配置"),
    (".cfg", "配置文件"),
    (".conf", "配置文件"),
    (".toml", "TOML 配置"),
    (".properties", "属性配置"),
    (".html", "HTML"),
    (".htm", "HTML"),
    (".css", "CSS"),
    (".js", "JavaScript"),
    (".ts", "TypeScript"),
    (".py", "Python"),
    (".sql", "SQL"),
    (".sh", "Shell"),
    (".bat", "批处理"),
    (".cmd", "批处理"),
    (".ps1", "PowerShell"),
    (".env", "环境变量"),
]
_FORMAT_MAP = dict(NOTE_FORMATS)
_ALLOWED_EXTS = tuple(sorted(_FORMAT_MAP.keys(), key=len, reverse=True))
_FORMAT_LABELS = dict(NOTE_FORMATS)

_BAD_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | {"LPT%d" % i for i in range(1, 10)}
_lock = threading.RLock()


def notes_root() -> Path:
    """笔记根目录：<数据目录>/notes。"""
    root = DATA_DIR / "notes"
    root.mkdir(parents=True, exist_ok=True)
    return root


def formats() -> list[dict]:
    return [{"ext": ext, "label": label} for ext, label in NOTE_FORMATS]


def _validate_segment(value, label: str, allow_env_only: bool = False) -> str:
    s = str(value if value is not None else "").strip()
    if not s:
        raise ValueError("%s不能为空" % label)
    if s in (".", ".."):
        raise ValueError("%s不能为 . 或 .." % label)
    if len(s) > MAX_SEGMENT_LEN:
        raise ValueError("%s过长（最多 %d 个字符）" % (label, MAX_SEGMENT_LEN))
    if _BAD_CHARS_RE.search(s):
        raise ValueError("%s包含非法字符（不能包含 \\ / : * ? \" < > |）" % label)
    if s.endswith(".") or s.endswith(" "):
        raise ValueError("%s不能以点或空格结尾" % label)
    if not allow_env_only and (s.startswith(".") and s != ".env"):
        # 以点开头的目录/笔记容易与系统隐藏文件混淆；.env 作为常见配置文件例外允许
        if label == "目录名称" or s.lower() in (".", ".."):
            raise ValueError("%s不能以点开头" % label)
    base = s.split(".", 1)[0].upper()
    if base in _RESERVED_NAMES:
        raise ValueError("%s不能使用 Windows 保留名称（如 CON、NUL、COM1）" % label)
    return s


def _normalize_rel_dir(value) -> str:
    raw = str(value or "").strip().replace("\\", "/")
    if not raw or raw == ".":
        return ""
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise ValueError("目录路径必须是 notes 下的相对路径")
    parts = raw.split("/")
    if any(not p for p in parts):
        raise ValueError("目录路径格式无效")
    return "/".join(_validate_segment(p, "目录名称") for p in parts)


def _split_note_name(name: str) -> tuple[str, str]:
    """拆分笔记文件名与扩展名；无扩展名返回 ('', '')，不支持的扩展名抛错。"""
    lower = name.lower()
    if lower == ".env":
        return "", ".env"
    for ext in _ALLOWED_EXTS:
        if lower.endswith(ext) and len(name) > len(ext):
            return name[: -len(ext)], ext
    if "." in name:
        suffix = name.rsplit(".", 1)[-1]
        if suffix:
            raise ValueError("不支持的笔记格式：.%s（支持 Markdown 及常见文本格式）" % suffix[:20])
    return name, ""


def _root_resolved() -> Path:
    return notes_root().resolve()


def _ensure_inside(path: Path):
    root = _root_resolved()
    try:
        candidate = path.resolve()
    except OSError as exc:
        raise ValueError("笔记路径无效：%s" % exc)
    try:
        candidate.relative_to(root)
    except ValueError:
        raise ValueError("笔记路径超出 notes 目录")
    return candidate


def _dir_path(rel_dir) -> Path:
    rel = _normalize_rel_dir(rel_dir)
    root = notes_root()
    target = root.joinpath(*rel.split("/")) if rel else root
    _ensure_inside(target)
    if not target.exists():
        raise FileNotFoundError("目录不存在：%s" % (rel or "根目录"))
    if not target.is_dir():
        raise ValueError("目标不是目录：%s" % rel)
    return target


def _note_path(rel_path) -> tuple[Path, str, str]:
    """解析笔记相对路径，返回 (绝对路径, 规范相对路径, 扩展名)。"""
    raw = str(rel_path or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("缺少笔记路径")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise ValueError("笔记路径必须是 notes 下的相对路径")
    parts = raw.split("/")
    if any(not p for p in parts):
        raise ValueError("笔记路径格式无效")
    if len(parts) > 12:
        raise ValueError("目录层级过深")
    for part in parts[:-1]:
        _validate_segment(part, "目录名称")
    filename = _validate_segment(parts[-1], "笔记名称")
    stem, ext = _split_note_name(filename)
    if ext not in _FORMAT_MAP:
        raise ValueError("不支持的笔记格式（支持 Markdown 及常见文本格式）")
    if not stem and ext != ".env":
        raise ValueError("笔记名称不能为空")
    if len(parts) > 1 and parts[-1].lower() == ".env":
        pass
    root = notes_root()
    target = root.joinpath(*parts)
    _ensure_inside(target)
    return target, "/".join(parts), ext


def _meta(path: Path, rel: str, ext: str | None = None) -> dict:
    st = path.stat()
    name = rel.rsplit("/", 1)[-1]
    folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
    ext = ext if ext is not None else (path.suffix.lower() if path.suffix else path.name.lower())
    return {
        "path": rel,
        "name": name,
        "dir": folder,
        "ext": ext,
        "format": _FORMAT_LABELS.get(ext, "文本"),
        "size": int(st.st_size),
        "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
        "modified_ts": float(st.st_mtime),
    }


def _normalize_content(content) -> str:
    if content is None:
        return ""
    if not isinstance(content, str):
        raise ValueError("笔记内容必须是文本")
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    if len(text.encode("utf-8", "replace")) > MAX_NOTE_BYTES:
        raise ValueError("笔记内容过大（单篇最多 20 MB）")
    return text


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".%d.%d.tmp" % (os.getpid(), int(time.time() * 1000) % 100000))
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _read_text(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise FileNotFoundError("笔记不存在：%s" % exc)
    if size > MAX_NOTE_BYTES:
        raise ValueError("笔记文件过大（%d 字节，单篇最多 20 MB），无法在编辑器中打开" % size)
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("笔记不是有效的 UTF-8 文本文件，无法编辑")
    except OSError as exc:
        raise ValueError("读取笔记失败：%s" % exc)
    return text.replace("\r\n", "\n").replace("\r", "\n")


# ---------------------------------------------------------------- 内部元数据（标签 / 最近打开 / 历史 / 回收站）
def _meta_dir() -> Path:
    d = notes_root() / ".meta"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _history_dir() -> Path:
    d = notes_root() / ".history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _trash_dir() -> Path:
    d = notes_root() / ".trash"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_json(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except Exception:  # noqa: BLE001
        return default


def _write_json(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".%d.tmp" % os.getpid())
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- 草稿（v3.0.58 第 7 项：自动保存 / 草稿恢复）
def _drafts_dir() -> Path:
    d = _meta_dir() / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _draft_file(rel: str) -> Path:
    return _drafts_dir() / (hashlib.sha1(rel.encode("utf-8")).hexdigest()[:24] + ".json")


def _drop_draft(rel: str) -> None:
    try:
        _draft_file(rel).unlink(missing_ok=True)
    except OSError:
        pass


def _move_drafts(old_prefix: str, new_prefix: str) -> None:
    """重命名笔记/目录时迁移草稿（按草稿内记录的列表路径前缀匹配）。"""
    try:
        folder = _drafts_dir()
        paths = list(folder.glob("*.json"))
    except OSError:
        return
    for path in paths:
        raw = _read_json(path, {})
        draft = raw.get("draft") if isinstance(raw, dict) else None
        if not isinstance(draft, dict):
            continue
        rel = str(draft.get("path") or "")
        if rel == old_prefix:
            new_rel = new_prefix
        elif rel.startswith(old_prefix + "/"):
            new_rel = new_prefix + rel[len(old_prefix):]
        else:
            continue
        draft["path"] = new_rel
        try:
            _write_json(_draft_file(new_rel), {"version": 1, "draft": draft})
            path.unlink(missing_ok=True)
        except OSError:
            pass


def get_draft(rel_path) -> dict:
    """读取指定笔记的未保存草稿（没有草稿时 draft 为 None）。"""
    _path, rel, _ext = _note_path(rel_path)
    raw = _read_json(_draft_file(rel), {})
    draft = raw.get("draft") if isinstance(raw, dict) else None
    if not isinstance(draft, dict) or not isinstance(draft.get("content"), str):
        return {"ok": True, "path": rel, "draft": None}
    return {"ok": True, "path": rel, "draft": {
        "path": rel, "content": draft.get("content") or "", "updated_at": str(draft.get("updated_at") or "")}}


def save_draft(rel_path, content) -> dict:
    """保存未保存草稿（自动保存）；内容与磁盘一致时自动清除草稿。"""
    path, rel, ext = _note_path(rel_path)
    text = _normalize_content(content)
    with _lock:
        if not path.is_file():
            raise FileNotFoundError("笔记不存在：%s" % rel)
        try:
            disk = _read_text(path)
        except Exception:  # noqa: BLE001
            disk = ""
        target = _draft_file(rel)
        if text == disk:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            return {"ok": True, "path": rel, "draft": None, "cleared": True}
        data = {"path": rel, "content": text,
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())}
        _write_json(target, {"version": 1, "draft": data})
        return {"ok": True, "path": rel, "draft": data, "cleared": False}


def discard_draft(rel_path) -> dict:
    """丢弃指定笔记的草稿。"""
    _path, rel, _ext = _note_path(rel_path)
    target = _draft_file(rel)
    existed = target.exists()
    try:
        target.unlink(missing_ok=True)
    except OSError:
        pass
    return {"ok": True, "path": rel, "removed": existed}


def normalize_tags(tags) -> list[str]:
    """清洗标签：支持列表或逗号/顿号/分号分隔的字符串，去除 # 前缀，去重并限制数量与长度。"""
    if tags is None:
        return []
    if isinstance(tags, str):
        raw = re.split(r"[,，、;；\n]+", tags)
    elif isinstance(tags, (list, tuple, set)):
        raw = list(tags)
    else:
        raw = [tags]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        text = re.sub(r"\s+", " ", str(item or "").strip().lstrip("#").strip())
        if not text:
            continue
        if len(text) > MAX_TAG_LEN:
            text = text[:MAX_TAG_LEN].rstrip()
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= MAX_TAGS_PER_NOTE:
            break
    return out


def _tags_path() -> Path:
    return _meta_dir() / "tags.json"


def _tag_map() -> dict[str, list[str]]:
    data = _read_json(_tags_path(), {})
    raw = data.get("tags") if isinstance(data, dict) else {}
    out: dict[str, list[str]] = {}
    if isinstance(raw, dict):
        for rel, tags in raw.items():
            clean = normalize_tags(tags)
            if isinstance(rel, str) and clean:
                out[rel] = clean
    return out


def _save_tag_map(mapping: dict[str, list[str]]) -> None:
    clean = {str(k): normalize_tags(v) for k, v in (mapping or {}).items()}
    clean = {k: v for k, v in clean.items() if v}
    _write_json(_tags_path(), {"version": 1, "tags": clean})


def set_tags(rel_path, tags) -> dict:
    """设置指定笔记的标签；笔记不存在时抛出 FileNotFoundError。"""
    _path, rel, _ext = _note_path(rel_path)
    if not _path.is_file():
        raise FileNotFoundError("笔记不存在：%s" % rel)
    clean = normalize_tags(tags)
    with _lock:
        mapping = _tag_map()
        if clean:
            mapping[rel] = clean
        else:
            mapping.pop(rel, None)
        _save_tag_map(mapping)
    return {"ok": True, "path": rel, "tags": clean}


def _recent_path() -> Path:
    return _meta_dir() / "recent.json"


def _recent_paths() -> list[str]:
    data = _read_json(_recent_path(), {})
    items = data.get("paths") if isinstance(data, dict) else []
    if not isinstance(items, list):
        return []
    return [str(p) for p in items if isinstance(p, str) and p]


def _touch_recent(rel: str) -> None:
    if not rel:
        return
    with _lock:
        paths = [rel] + [p for p in _recent_paths() if p != rel]
        _write_json(_recent_path(), {"version": 1, "paths": paths[:MAX_RECENT]})


def _drop_note_meta(rel: str) -> None:
    mapping = _tag_map()
    if rel in mapping:
        mapping.pop(rel, None)
        _save_tag_map(mapping)
    recent = [p for p in _recent_paths() if p != rel]
    _write_json(_recent_path(), {"version": 1, "paths": recent[:MAX_RECENT]})


def _migrate_folder_meta(old_dir: str, new_dir: str) -> None:
    """目录重命名后，把其下所有笔记的标签 / 最近打开 / 版本历史索引迁移到新目录前缀。"""
    if not old_dir or not new_dir or old_dir == new_dir:
        return
    prefix = old_dir + "/"
    keys = set()
    for key in _tag_map():
        if isinstance(key, str) and key.startswith(prefix):
            keys.add(key)
    for key in _recent_paths():
        if isinstance(key, str) and key.startswith(prefix):
            keys.add(key)
    notes_map = _history_index().get("notes") or {}
    for key in notes_map:
        if isinstance(key, str) and key.startswith(prefix):
            keys.add(key)
    for key in sorted(keys):
        _migrate_note_meta(key, new_dir + key[len(old_dir):])


def _migrate_note_meta(old_rel: str, new_rel: str) -> None:
    if not old_rel or not new_rel or old_rel == new_rel:
        return
    mapping = _tag_map()
    if old_rel in mapping:
        tags = mapping.pop(old_rel)
        if new_rel not in mapping:
            mapping[new_rel] = tags
        _save_tag_map(mapping)
    recent = _recent_paths()
    if old_rel in recent:
        migrated = []
        for p in recent:
            q = new_rel if p == old_rel else p
            if q not in migrated:
                migrated.append(q)
        _write_json(_recent_path(), {"version": 1, "paths": migrated[:MAX_RECENT]})
    index = _history_index()
    notes_map = index.get("notes")
    if isinstance(notes_map, dict) and old_rel in notes_map:
        entries = notes_map.pop(old_rel)
        if isinstance(entries, list):
            merged = entries + list(notes_map.get(new_rel) or [])
            merged.sort(key=lambda e: float(e.get("ts") or 0))
            notes_map[new_rel] = merged[-MAX_HISTORY_PER_NOTE:]
            _write_history_index(index)


# ---------------------------------------------------------------- 版本历史
def _history_index_path() -> Path:
    return _history_dir() / "index.json"


def _history_index() -> dict:
    data = _read_json(_history_index_path(), {})
    if not isinstance(data.get("notes"), dict):
        data = {"version": 1, "notes": {}}
    return data


def _write_history_index(index: dict) -> None:
    _write_json(_history_index_path(), index)


def _history_file(entry: dict) -> Path:
    rel_file = str(entry.get("file") or "").replace("\\", "/")
    if not rel_file or rel_file.startswith("/") or ".." in rel_file.split("/"):
        return Path()
    base = _history_dir().resolve()
    candidate = (base / "files" / rel_file).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return Path()
    return candidate


def _record_history(rel: str, old_text: str, force: bool = False) -> bool:
    """保存旧内容快照；默认在 HISTORY_MIN_INTERVAL 内合并（只保留间隔快照），force=True 强制记录。"""
    if not rel or old_text is None:
        return False
    if not str(old_text).strip():
        return False
    with _lock:
        index = _history_index()
        notes_map = index["notes"]
        entries = list(notes_map.get(rel) or [])
        now = time.time()
        if entries and not force:
            try:
                if now - float(entries[-1].get("ts") or 0) < float(HISTORY_MIN_INTERVAL):
                    return False
            except (TypeError, ValueError):
                pass
        key = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:16]
        folder = _history_dir() / "files" / key
        folder.mkdir(parents=True, exist_ok=True)
        seq = int(now * 1000)
        vid = str(seq)
        while (folder / (vid + ".txt")).exists():
            seq += 1
            vid = str(seq)
        _atomic_write(folder / (vid + ".txt"), old_text)
        entry = {
            "id": vid,
            "ts": now,
            "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "size": len(old_text.encode("utf-8", "replace")),
            "file": key + "/" + vid + ".txt",
        }
        entries.append(entry)
        while len(entries) > MAX_HISTORY_PER_NOTE:
            dropped = entries.pop(0)
            try:
                dropped_path = _history_file(dropped)
                if dropped_path and dropped_path.is_file():
                    dropped_path.unlink()
            except OSError:
                pass
        notes_map[rel] = entries
        _write_history_index(index)
    return True


def history_list(rel_path) -> dict:
    path, rel, _ext = _note_path(rel_path)
    if not path.is_file():
        raise FileNotFoundError("笔记不存在：%s" % rel)
    with _lock:
        entries = list((_history_index().get("notes") or {}).get(rel) or [])
    versions = []
    for entry in reversed(entries):
        versions.append({
            "id": str(entry.get("id") or ""),
            "time": str(entry.get("time") or ""),
            "ts": float(entry.get("ts") or 0),
            "size": int(entry.get("size") or 0),
        })
    return {"ok": True, "path": rel, "versions": versions, "max": MAX_HISTORY_PER_NOTE}


def _find_history_entry(rel: str, version_id) -> dict:
    vid = str(version_id or "").strip()
    if not vid:
        raise ValueError("缺少历史版本标识")
    for entry in (_history_index().get("notes") or {}).get(rel) or []:
        if str(entry.get("id") or "") == vid:
            return entry
    raise FileNotFoundError("历史版本不存在或已清理")


def history_read(rel_path, version_id) -> dict:
    _path, rel, _ext = _note_path(rel_path)
    with _lock:
        entry = _find_history_entry(rel, version_id)
        snap = _history_file(entry)
        if not snap.is_file():
            raise FileNotFoundError("历史版本文件已丢失")
        content = _read_text(snap)
    return {"ok": True, "path": rel, "id": str(entry.get("id") or ""),
            "time": str(entry.get("time") or ""), "content": content}


def history_restore(rel_path, version_id) -> dict:
    path, rel, ext = _note_path(rel_path)
    with _lock:
        if not path.is_file():
            raise FileNotFoundError("笔记不存在：%s" % rel)
        entry = _find_history_entry(rel, version_id)
        snap = _history_file(entry)
        if not snap.is_file():
            raise FileNotFoundError("历史版本文件已丢失")
        restored = _read_text(snap)
        current = _read_text(path)
        if current != restored:
            _record_history(rel, current, force=True)
        _atomic_write(path, restored)
        data = _meta(path, rel, ext)
        data["tags"] = _tag_map().get(rel, [])
    data.update({"ok": True, "content": restored, "restored": str(entry.get("id") or ""),
                 "restored_time": str(entry.get("time") or "")})
    return data


# ---------------------------------------------------------------- 回收站
def _trash_entry_dir(trash_id) -> Path:
    tid = str(trash_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", tid):
        raise ValueError("回收站条目无效")
    base = _trash_dir().resolve()
    target = (base / tid).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise ValueError("回收站条目无效")
    return target


def _trash_meta(entry_dir: Path) -> dict | None:
    meta = _read_json(entry_dir / "meta.json", {})
    if not isinstance(meta, dict) or not meta.get("path"):
        return None
    return meta


def _note_preview_text(text: str, limit: int = 100) -> str:
    plain = _plain_text_from_content(text)
    clean = re.sub(r"\s+", " ", plain).strip()
    return clean[:limit] + ("…" if len(clean) > limit else "")


def list_trash() -> dict:
    base = _trash_dir()
    items = []
    with _lock:
        try:
            dirs = [p for p in base.iterdir() if p.is_dir() and not p.is_symlink()]
        except OSError:
            dirs = []
        for entry_dir in dirs:
            meta = _trash_meta(entry_dir)
            if not meta:
                continue
            item = {
                "id": entry_dir.name,
                "path": str(meta.get("path") or ""),
                "name": str(meta.get("name") or ""),
                "dir": str(meta.get("dir") or ""),
                "ext": str(meta.get("ext") or ""),
                "deleted": str(meta.get("deleted") or ""),
                "deleted_ts": float(meta.get("deleted_ts") or 0),
                "size": int(meta.get("size") or 0),
                "tags": normalize_tags(meta.get("tags") or []),
                "preview": str(meta.get("preview") or ""),
            }
            items.append(item)
    items.sort(key=lambda x: (-x["deleted_ts"], x["name"].lower()))
    return {"ok": True, "items": items}


def _unique_rel_path(folder: Path, filename: str) -> tuple[Path, str]:
    """在 folder 下为恢复文件挑选可用名称（重名时追加「(已恢复)」「(已恢复 2)」）。"""
    raw = _split_note_name(filename)
    stem, ext = raw
    if not stem and ext == ".env":
        stem, ext = ".env", ""
    candidates = [filename]
    base = (stem or filename) + " (已恢复)"
    candidates.append(base + ext)
    for i in range(2, 100):
        candidates.append(base + " " + str(i) + ext)
    root = notes_root().resolve()
    for cand in candidates:
        try:
            clean = _validate_segment(cand, "笔记名称")
        except ValueError:
            continue
        target = folder / clean
        try:
            target.resolve().relative_to(root)
        except ValueError:
            continue
        if not target.exists():
            rel_dir = "" if folder.resolve() == root else folder.resolve().relative_to(root).as_posix()
            return target, (rel_dir + "/" + clean) if rel_dir else clean
    raise ValueError("无法为恢复的笔记生成可用名称，请先清理同名文件")


def restore_trash(trash_id) -> dict:
    entry_dir = _trash_entry_dir(trash_id)
    with _lock:
        meta = _trash_meta(entry_dir)
        if not meta:
            raise FileNotFoundError("回收站条目不存在或已清理")
        content_path = entry_dir / "content"
        if not content_path.is_file():
            raise FileNotFoundError("回收站条目内容已丢失")
        old_path, old_rel, _old_ext = _note_path(meta.get("path"))
        folder = old_path.parent
        folder.mkdir(parents=True, exist_ok=True)
        # 目录名本身必须仍合法且在 notes 内
        _ensure_inside(folder)
        if old_path.exists():
            target, rel = _unique_rel_path(folder, meta.get("name") or old_path.name)
            _split_note_name(target.name)
            ext = target.name[target.name.rfind("."):] if "." in target.name else _old_ext
        else:
            target, rel, ext = old_path, old_rel, _old_ext
        os.replace(str(content_path), str(target))
        tags = normalize_tags(meta.get("tags") or [])
        mapping = _tag_map()
        if tags:
            mapping[rel] = tags
        else:
            mapping.pop(rel, None)
        _save_tag_map(mapping)
        shutil.rmtree(entry_dir, ignore_errors=True)
        data = _meta(target, rel, ext)
    data.update({"ok": True, "restored_from": entry_dir.name, "tags": tags})
    return data


def purge_trash(trash_id) -> dict:
    entry_dir = _trash_entry_dir(trash_id)
    with _lock:
        if not entry_dir.is_dir():
            raise FileNotFoundError("回收站条目不存在或已清理")
        shutil.rmtree(entry_dir, ignore_errors=True)
    return {"ok": True, "purged": entry_dir.name}


def empty_trash() -> dict:
    base = _trash_dir()
    removed = 0
    with _lock:
        try:
            dirs = [p for p in base.iterdir() if p.is_dir() and not p.is_symlink()]
        except OSError:
            dirs = []
        for entry_dir in dirs:
            try:
                shutil.rmtree(entry_dir)
                removed += 1
            except OSError:
                pass
    return {"ok": True, "removed": removed}


def list_notes() -> dict:
    """列出全部分录与笔记（只返回 notes 目录内合法扩展名的文本文件）。"""
    root = notes_root()
    folders: list[str] = []
    items: list[dict] = []
    with _lock:
        for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
            dirnames[:] = sorted([d for d in dirnames if not d.startswith(".") and not Path(dirpath, d).is_symlink()], key=str.lower)
            base = Path(dirpath)
            rel_dir = "" if base == root else base.relative_to(root).as_posix()
            for d in dirnames:
                rel = (rel_dir + "/" + d) if rel_dir else d
                folders.append(rel)
            for fn in sorted(filenames, key=str.lower):
                try:
                    _stem, ext = _split_note_name(fn)
                except ValueError:
                    continue
                if ext not in _FORMAT_MAP:
                    continue
                p = base / fn
                if p.is_symlink() or not p.is_file():
                    continue
                rel = (rel_dir + "/" + fn) if rel_dir else fn
                try:
                    items.append(_meta(p, rel, ext))
                except OSError:
                    continue
    folders.sort(key=lambda x: x.lower())
    items.sort(key=lambda x: x["path"].lower())
    with _lock:
        tag_map = _tag_map()
        existing = {item["path"] for item in items}
        all_tags_set: dict[str, str] = {}
        for item in items:
            note_tags = tag_map.get(item["path"], [])
            item["tags"] = note_tags
            for tag in note_tags:
                all_tags_set.setdefault(tag.lower(), tag)
        all_tags = sorted(all_tags_set.values(), key=lambda s: s.lower())
        recent = [p for p in _recent_paths() if p in existing][:MAX_RECENT]
    return {
        "ok": True,
        "root": str(root),
        "folders": folders,
        "notes": items,
        "formats": formats(),
        "max_bytes": MAX_NOTE_BYTES,
        "all_tags": all_tags,
        "recent": recent,
    }


def create_folder(parent_dir, name) -> dict:
    parent = _dir_path(parent_dir)
    clean = _validate_segment(name, "目录名称")
    rel_parent = _normalize_rel_dir(parent_dir)
    target = parent / clean
    _ensure_inside(target)
    with _lock:
        if target.exists():
            raise ValueError("同名目录已存在：%s" % clean)
        target.mkdir()
    rel = (rel_parent + "/" + clean) if rel_parent else clean
    return {"ok": True, "dir": rel, "folders": list_notes()["folders"]}


def create_note(dir_name, name, ext: str = "", content: str = "") -> dict:
    folder = _dir_path(dir_name)
    clean = _validate_segment(name, "笔记名称")
    stem, found_ext = _split_note_name(clean)
    if found_ext:
        use_ext = found_ext
        filename = clean
    else:
        use_ext = str(ext or "").strip().lower()
        if not use_ext:
            use_ext = ".md"
        if not use_ext.startswith("."):
            use_ext = "." + use_ext
        if use_ext not in _FORMAT_MAP:
            raise ValueError("不支持的笔记格式：%s" % use_ext)
        if not stem:
            raise ValueError("笔记名称不能为空")
        filename = stem + use_ext
    stem2, ext2 = _split_note_name(filename)
    if ext2 not in _FORMAT_MAP or (not stem2 and ext2 != ".env"):
        raise ValueError("笔记名称或格式无效")
    target = folder / filename
    _ensure_inside(target)
    text = _normalize_content(content)
    rel_dir = _normalize_rel_dir(dir_name)
    rel = (rel_dir + "/" + filename) if rel_dir else filename
    with _lock:
        if target.exists():
            raise ValueError("同名笔记已存在：%s" % filename)
        _atomic_write(target, text)
        data = _meta(target, rel, ext2)
        try:
            _touch_recent(rel)
        except Exception:  # noqa: BLE001
            pass
    data.update({"ok": True, "content": text})
    return data


def read_note(rel_path, touch_recent: bool = True) -> dict:
    path, rel, ext = _note_path(rel_path)
    with _lock:
        if not path.is_file():
            raise FileNotFoundError("笔记不存在：%s" % rel)
        text = _read_text(path)
        data = _meta(path, rel, ext)
        data["tags"] = _tag_map().get(rel, [])
    if touch_recent:
        try:
            _touch_recent(rel)
        except Exception:  # noqa: BLE001
            pass
    data.update({"ok": True, "content": text})
    return data


def save_note(rel_path, content) -> dict:
    path, rel, ext = _note_path(rel_path)
    text = _normalize_content(content)
    with _lock:
        if not path.is_file():
            raise FileNotFoundError("笔记不存在：%s" % rel)
        try:
            old_text = _read_text(path)
        except Exception:  # noqa: BLE001
            old_text = ""
        if old_text != text and old_text.strip():
            try:
                _record_history(rel, old_text)
            except Exception:  # noqa: BLE001
                pass
        _atomic_write(path, text)
        _drop_draft(rel)
        data = _meta(path, rel, ext)
        data["tags"] = _tag_map().get(rel, [])
        try:
            _touch_recent(rel)
        except Exception:  # noqa: BLE001
            pass
    data.update({"ok": True, "content": text})
    return data


def rename_note(rel_path, new_name) -> dict:
    old_path, old_rel, old_ext = _note_path(rel_path)
    clean = _validate_segment(new_name, "笔记名称")
    stem, ext = _split_note_name(clean)
    if not ext:
        filename = clean + old_ext
        ext = old_ext
    else:
        filename = clean
    stem2, ext2 = _split_note_name(filename)
    if ext2 not in _FORMAT_MAP or (not stem2 and ext2 != ".env"):
        raise ValueError("笔记名称或格式无效")
    target = old_path.with_name(filename)
    _ensure_inside(target)
    rel_dir = old_rel.rsplit("/", 1)[0] if "/" in old_rel else ""
    new_rel = (rel_dir + "/" + filename) if rel_dir else filename
    with _lock:
        if not old_path.is_file():
            raise FileNotFoundError("笔记不存在：%s" % old_rel)
        if target == old_path:
            data = _meta(old_path, old_rel, ext2)
            data["ok"] = True
            return data
        if target.exists():
            raise ValueError("同名笔记已存在：%s" % filename)
        os.rename(old_path, target)
        _migrate_note_meta(old_rel, new_rel)
        _move_drafts(old_rel, new_rel)
        data = _meta(target, new_rel, ext2)
        data["tags"] = _tag_map().get(new_rel, [])
    data["ok"] = True
    data["old_path"] = old_rel
    return data


def delete_note(rel_path) -> dict:
    """删除笔记：先移入 notes/.trash 回收站（可在三端恢复或彻底删除）。"""
    path, rel, ext = _note_path(rel_path)
    with _lock:
        if not path.is_file():
            raise FileNotFoundError("笔记不存在：%s" % rel)
        now = time.time()
        tid = time.strftime("%Y%m%d%H%M%S", time.localtime(now)) + "_%03d_" % int((now % 1) * 1000)
        tid += hashlib.sha1((rel + str(now)).encode("utf-8")).hexdigest()[:6]
        entry_dir = _trash_entry_dir(tid)
        counter = 1
        while entry_dir.exists():
            entry_dir = _trash_entry_dir(tid + "_" + str(counter))
            counter += 1
        content_path = entry_dir / "content"
        size = int(path.stat().st_size)
        try:
            preview = _note_preview_text(_read_text(path))
        except Exception:  # noqa: BLE001
            preview = ""
        tags = _tag_map().get(rel, [])
        meta = {
            "id": entry_dir.name,
            "path": rel,
            "name": path.name,
            "dir": rel.rsplit("/", 1)[0] if "/" in rel else "",
            "ext": ext,
            "deleted": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "deleted_ts": now,
            "size": size,
            "tags": tags,
            "preview": preview,
        }
        entry_dir.mkdir(parents=True, exist_ok=False)
        try:
            _write_json(entry_dir / "meta.json", meta)
            os.replace(str(path), str(content_path))
        except Exception:
            shutil.rmtree(entry_dir, ignore_errors=True)
            raise
        _drop_note_meta(rel)
        _drop_draft(rel)
    return {"ok": True, "deleted": rel, "trash_id": entry_dir.name}


def rename_folder(rel_dir, new_name) -> dict:
    """重命名目录（同父目录内改名）；同步迁移其下笔记的标签、最近打开与版本历史索引。"""
    rel = _normalize_rel_dir(rel_dir)
    if not rel:
        raise ValueError("不能重命名笔记根目录")
    clean = _validate_segment(new_name, "目录名称")
    old_path = _dir_path(rel)
    _ensure_inside(old_path)
    target = old_path.parent / clean
    _ensure_inside(target)
    old_name = old_path.name
    parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
    new_rel = (parent_rel + "/" + clean) if parent_rel else clean
    with _lock:
        if clean == old_name:
            return {"ok": True, "dir": rel, "old_dir": rel, "folders": list_notes()["folders"]}
        same_path = os.path.normcase(str(target.resolve())) == os.path.normcase(str(old_path.resolve()))
        if target.exists() and not same_path:
            raise ValueError("同名目录已存在：%s" % clean)
        try:
            os.rename(old_path, target)
        except OSError as exc:
            raise ValueError("重命名目录失败：%s" % exc)
        _migrate_folder_meta(rel, new_rel)
        _move_drafts(rel, new_rel)
    return {"ok": True, "dir": new_rel, "old_dir": rel, "folders": list_notes()["folders"]}


def delete_folder(rel_dir) -> dict:
    rel = _normalize_rel_dir(rel_dir)
    if not rel:
        raise ValueError("不能删除笔记根目录")
    target = _dir_path(rel)
    _ensure_inside(target)
    with _lock:
        try:
            children = list(target.iterdir())
        except OSError as exc:
            raise ValueError("读取目录失败：%s" % exc)
        if children:
            raise ValueError("目录不为空，请先删除其中的笔记或子目录")
        target.rmdir()
    return {"ok": True, "deleted": rel}


# ---------------------------------------------------------------- 纯文本提取与全文搜索
_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_END_RE = re.compile(r"(?i)</(?:p|div|li|blockquote|h[1-6]|pre|tr)>")
_BR_RE = re.compile(r"(?i)<br\s*/?>")


def _plain_text_from_content(content) -> str:
    """把富文本 HTML 片段转为用于搜索 / 预览的纯文本（不包含 data URI 图片数据）。"""
    text = str(content or "")
    if not is_rich_content(text):
        return text
    frag = rich_fragment(text)
    frag = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", frag)
    frag = re.sub(r"(?i)<img\b[^>]*>", " ", frag)
    frag = _BR_RE.sub("\n", frag)
    frag = _BLOCK_END_RE.sub("\n", frag)
    frag = _TAG_RE.sub("", frag)
    frag = html.unescape(frag).replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in frag.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def plain_text(content) -> str:
    """公开的富文本纯文本提取（供 Tk / 原生 / 测试预览使用）。"""
    return _plain_text_from_content(content)


def search_notes(query="", tag="", limit: int = SEARCH_LIMIT) -> dict:
    """在标题、目录与正文中做不区分大小写的全文搜索（空格分隔多关键词按 AND 匹配）。"""
    q = str(query or "").strip()
    tag_filter = str(tag or "").strip().lstrip("#").strip()
    tokens = [t for t in re.split(r"\s+", q) if t]
    token_lowers = [t.lower() for t in tokens]
    try:
        max_results = max(1, min(500, int(limit or SEARCH_LIMIT)))
    except (TypeError, ValueError):
        max_results = SEARCH_LIMIT
    results: list[dict] = []
    with _lock:
        listing = list_notes()
        for item in listing["notes"]:
            tags = item.get("tags") or []
            if tag_filter and tag_filter.lower() not in [str(t).lower() for t in tags]:
                continue
            path = item["path"]
            try:
                text = _read_text(Path(listing["root"]) / path.replace("/", os.sep))
            except Exception:  # noqa: BLE001
                continue
            plain = _plain_text_from_content(text)
            plain_flat = re.sub(r"\s+", " ", plain).strip()
            title_hay = (item["name"] + " " + item.get("dir", "")).lower()
            body_lower = plain.lower()
            if token_lowers:
                title_hits = sum(1 for tok in token_lowers if tok in title_hay)
                all_hay = title_hay + "\n" + body_lower
                if not all(tok in all_hay for tok in token_lowers):
                    continue
                snippet = ""
                first_pos = -1
                for tok in token_lowers:
                    pos = body_lower.find(tok)
                    if pos >= 0 and (first_pos < 0 or pos < first_pos):
                        first_pos = pos
                if first_pos >= 0:
                    left = max(0, first_pos - 28)
                    right = min(len(plain_flat), first_pos + len(tokens[0]) + 48)
                    snippet = ("…" if left > 0 else "") + plain_flat[left:right] + ("…" if right < len(plain_flat) else "")
                else:
                    snippet = plain_flat[:86] + ("…" if len(plain_flat) > 86 else "")
                score = 2 if title_hits > 0 else 1
            else:
                if tag_filter and (not tokens) and not plain_flat:
                    snippet = ""
                else:
                    snippet = plain_flat[:86] + ("…" if len(plain_flat) > 86 else "")
                score = 0
            results.append({
                "path": path,
                "name": item["name"],
                "dir": item.get("dir", ""),
                "ext": item.get("ext", ""),
                "format": item.get("format", ""),
                "size": item.get("size", 0),
                "modified": item.get("modified", ""),
                "modified_ts": item.get("modified_ts", 0),
                "tags": tags,
                "snippet": snippet,
                "score": score,
            })
    results.sort(key=lambda x: (-x["score"], -float(x["modified_ts"] or 0), x["name"].lower()))
    total = len(results)
    return {"ok": True, "query": q, "tag": tag_filter, "results": results[:max_results], "total": total}


# ---------------------------------------------------------------- 标准 Markdown 导入 / 导出
def _md_escape(text) -> str:
    s = str(text or "")
    for ch in ("\\", "*", "_", "`", "[", "]", "<", ">"):
        s = s.replace(ch, "\\" + ch)
    return s


class _RichMarkdownParser(HTMLParser):
    """把三端统一富文本 HTML 片段转成标准 Markdown（保留加粗、标题（大字号）、代码块与 data URI 图片）。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.cur: list[str] = []
        self.size = 14
        self.para_size = 14
        self.bold = 0
        self.has_img = False
        self.fmt_stack: list[tuple] = []
        self.link_stack: list[tuple] = []
        self.in_pre = False
        self.pre: list[str] = []

    def _flush_para(self):
        text = "".join(self.cur).strip("\n")
        self.cur = []
        size = self.para_size
        has_img = self.has_img
        self.size = 14
        self.para_size = 14
        self.bold = 0
        self.has_img = False
        if not text.strip():
            return
        plain = text.replace("**", "")
        if not has_img and "\n" not in text and size >= 18 and plain.strip():
            level = 1 if size >= 24 else (2 if size >= 20 else 3)
            self.blocks.append("#" * level + " " + plain.strip())
            return
        self.blocks.append(text.strip())

    def _flush_pre(self):
        code = "".join(self.pre).replace("\r\n", "\n").replace("\r", "\n")
        code = code.rstrip("\n")
        self.pre = []
        fence = "~~~~" if "```" in code else "```"
        self.blocks.append(fence + "\n" + code + "\n" + fence)

    def handle_starttag(self, tag, attrs):
        tag = str(tag or "").lower()
        a = {str(k).lower(): (v or "") for k, v in attrs}
        if tag == "pre":
            self._flush_para()
            self.in_pre = True
            self.pre = []
            return
        if self.in_pre:
            return
        if tag in ("p", "div", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush_para()
        elif tag in ("b", "strong"):
            self.fmt_stack.append((tag, self.size, self.bold))
            self.bold += 1
        elif tag in ("span", "font"):
            self.fmt_stack.append((tag, self.size, self.bold))
            style = a.get("style", "")
            m = re.search(r"(?:^|;)\s*font-size\s*:\s*([^;]+)", style, re.I)
            if m:
                raw = m.group(1).strip().lower()
                mm = re.match(r"^(\d+(?:\.\d+)?)\s*(px|pt)?$", raw)
                if mm:
                    num = float(mm.group(1))
                    if (mm.group(2) or "px") == "pt":
                        num = num * 4.0 / 3.0
                    px = int(round(num))
                    if 8 <= px <= 72:
                        self.size = max(self.size, px)
                        self.para_size = max(self.para_size, px)
            m = re.search(r"(?:^|;)\s*font-weight\s*:\s*([^;]+)", style, re.I)
            if m and (m.group(1).strip().lower() == "bold" or (m.group(1).strip().isdigit() and int(m.group(1).strip()) >= 600)):
                self.bold += 1
        elif tag == "a":
            href = a.get("href", "").strip()
            self.fmt_stack.append((tag, self.size, self.bold))
            if href:
                self.link_stack.append((href, len(self.cur)))
        elif tag == "br":
            self.cur.append("  \n")
        elif tag == "img":
            src = a.get("src", "").strip()
            if src:
                alt = a.get("alt", "").strip() or "图片"
                self.cur.append("![" + _md_escape(alt) + "](" + src.replace(")", "%29") + ")")
                self.has_img = True

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if str(tag or "").lower() not in ("br", "img"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = str(tag or "").lower()
        if tag == "pre":
            if self.in_pre:
                self._flush_pre()
            self.in_pre = False
            return
        if self.in_pre:
            return
        if tag in ("p", "div", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush_para()
            return
        if tag == "a" and self.link_stack:
            href, start = self.link_stack.pop()
            inner = "".join(self.cur[start:]).replace("**", "").strip()
            del self.cur[start:]
            if inner and href:
                self.cur.append("[" + inner + "](" + href.replace(")", "%29") + ")")
        for idx in range(len(self.fmt_stack) - 1, -1, -1):
            if self.fmt_stack[idx][0] == tag:
                _t, prev_size, prev_bold = self.fmt_stack[idx]
                del self.fmt_stack[idx:]
                self.size = prev_size
                self.bold = prev_bold
                break

    def handle_data(self, data):
        if not data:
            return
        if self.in_pre:
            self.pre.append(data)
            return
        text = _md_escape(data)
        if self.bold > 0 and text.strip():
            m = re.match(r"^(\s*)(.*?)(\s*)$", text, re.S)
            if m:
                text = m.group(1) + "**" + m.group(2) + "**" + m.group(3)
        self.cur.append(text)

    def finish(self) -> str:
        if self.in_pre and self.pre:
            self._flush_pre()
            self.in_pre = False
        self._flush_para()
        result = "\n\n".join(b for b in self.blocks if b is not None)
        return (result + "\n") if result else ""


def html_fragment_to_markdown(fragment: str) -> str:
    parser = _RichMarkdownParser()
    try:
        parser.feed(str(fragment or ""))
        parser.close()
    except Exception:  # noqa: BLE001
        pass
    return parser.finish()


def _md_inline_to_html(text: str) -> str:
    s = str(text or "")
    tokens: dict[str, str] = {}

    def stash(html_part: str) -> str:
        key = "\x00T%d\x00" % len(tokens)
        tokens[key] = html_part
        return key

    # 行内代码：不保留代码样式，但代码内的 Markdown 符号不参与解析
    s = re.sub(r"`([^`\n]+)`", lambda m: stash(html.escape(m.group(1), quote=False)), s)

    def repl_img(m):
        alt = m.group(1) or "图片"
        url = html.unescape(m.group(2)).strip()
        if re.match(r"^data:image/(?:png|jpe?g|gif|webp|bmp);base64,[A-Za-z0-9+/=\s]+$", url, re.I):
            return stash('<img src="' + html.escape(re.sub(r"\s+", "", url), quote=True) + '">')
        return stash(html.escape(alt, quote=False))

    s = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", repl_img, s)

    def repl_link(m):
        label = m.group(1)
        url = html.unescape(m.group(2)).strip()
        if url.lower().startswith("www."):
            url = "http://" + url
        if re.match(r"^https?://", url, re.I):
            return stash('<a href="' + html.escape(url, quote=True) + '">' + html.escape(label, quote=False) + "</a>")
        return stash(html.escape(label, quote=False))

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", repl_link, s)
    # 反斜杠转义字符先替换为占位符，避免参与后续加粗解析
    s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!<>])", lambda m: stash(html.escape(m.group(1), quote=False)), s)
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"__(.+?)__", r"<b>\1</b>", s)
    # 单星号 / 下划线斜体在统一富文本子集中无对应样式，去掉标记保留文字
    s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"\1", s)
    # 裸网址自动识别为可点击链接（http/https 或 www. 开头）
    def repl_bare(m):
        raw = m.group(0)
        trail = ""
        while raw and raw[-1] in ".,;:!?，。；：！？）)]":
            trail = raw[-1] + trail
            raw = raw[:-1]
        if not raw:
            return m.group(0)
        href = raw if raw.lower().startswith("http") else "http://" + raw
        return '<a href="' + href + '">' + raw + "</a>" + trail

    s = re.sub(r"(?:https?://|www\.)[^\s<>\"'\u4e00-\u9fff]+", repl_bare, s, flags=re.I)
    for key, val in tokens.items():
        s = s.replace(key, val)
    return s


_MD_HEADING_SIZES = {1: 24, 2: 22, 3: 20, 4: 18, 5: 16, 6: 14}


def markdown_to_rich_fragment(text: str) -> str:
    """把标准 Markdown 文本转成三端统一富文本 HTML 片段（不含 RICH_PREFIX 首行）。"""
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = s.split("\n")
    out: list[str] = []
    para: list[str] = []

    def flush_para():
        if not para:
            return
        raw = [ln.strip() for ln in para]
        para.clear()
        while raw and not raw[0]:
            raw.pop(0)
        while raw and not raw[-1]:
            raw.pop()
        if not raw:
            return
        html_lines = []
        for ln in raw:
            if not ln:
                html_lines.append("<br>")
                continue
            if ln.startswith(">"):
                ln = ln[1:].lstrip()
            html_lines.append(_md_inline_to_html(ln))
        out.append("<p>" + "".join(html_lines) + "</p>")

    i = 0
    fence = ""
    code_lines: list[str] = []
    while i < len(lines):
        line = lines[i]
        if fence:
            mclose = re.match(r"^\s*(`{3,}|~{3,})\s*$", line)
            if mclose and mclose.group(1)[0] == fence[0] and len(mclose.group(1)) >= len(fence):
                out.append("<pre><code>" + html.escape("\n".join(code_lines), quote=False) + "</code></pre>")
                fence = ""
                code_lines = []
            else:
                code_lines.append(line)
            i += 1
            continue
        mopen = re.match(r"^\s*(`{3,}|~{3,})", line)
        if mopen:
            flush_para()
            fence = mopen.group(1)
            code_lines = []
            i += 1
            continue
        if not line.strip():
            flush_para()
            i += 1
            continue
        mh = re.match(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if mh:
            flush_para()
            level = len(mh.group(1))
            size = _MD_HEADING_SIZES.get(level, 14)
            inner = _md_inline_to_html(mh.group(2))
            if size == 14:
                out.append("<p><b>" + inner + "</b></p>")
            else:
                out.append('<p><b><span style="font-size:%dpx;">%s</span></b></p>' % (size, inner))
            i += 1
            continue
        para.append(line)
        i += 1
    if fence:
        out.append("<pre><code>" + html.escape("\n".join(code_lines), quote=False) + "</code></pre>")
    flush_para()
    return "".join(out)


def _unique_md_filename(folder: Path, stem: str) -> str:
    base = stem or "导入笔记"
    candidates = [base + ".md", base + " (2).md"]
    for i in range(3, 200):
        candidates.append(base + " (" + str(i) + ").md")
    root = notes_root().resolve()
    for cand in candidates:
        try:
            clean = _validate_segment(cand, "笔记名称")
        except ValueError:
            continue
        target = folder / clean
        try:
            target.resolve().relative_to(root)
        except ValueError:
            continue
        if not target.exists():
            return clean
    raise ValueError("无法生成可用的导入文件名")


def import_markdown_text(dir_name, name, text) -> dict:
    """把标准 Markdown 文本导入为富文本笔记（文件扩展名固定 .md；重名时自动追加序号）。"""
    folder = _dir_path(dir_name)
    raw_name = str(name or "").replace("\\", "/").split("/")[-1].strip() or "导入笔记.md"
    stem = raw_name
    m = re.match(r"^(.*?)(\.[A-Za-z0-9]+)$", raw_name)
    if m and m.group(1):
        stem = m.group(1)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip().rstrip(".")
    if not stem or stem.upper() in _RESERVED_NAMES:
        stem = "导入笔记"
    if len(stem) > MAX_SEGMENT_LEN - 8:
        stem = stem[: MAX_SEGMENT_LEN - 8].rstrip()
    rel_dir = _normalize_rel_dir(dir_name)
    content = _normalize_content(RICH_PREFIX + "\n" + markdown_to_rich_fragment(text))
    with _lock:
        filename = _unique_md_filename(folder, stem)
        target = folder / filename
        _ensure_inside(target)
        _atomic_write(target, content)
        rel = (rel_dir + "/" + filename) if rel_dir else filename
        data = _meta(target, rel, ".md")
        try:
            _touch_recent(rel)
        except Exception:  # noqa: BLE001
            pass
    data.update({"ok": True, "content": content, "imported": True})
    return data


def export_markdown_note(rel_path) -> dict:
    """读取笔记并转换为标准 Markdown 文档；旧纯文本 / 非富文本内容原样导出。"""
    data = read_note(rel_path, touch_recent=False)
    content = data["content"]
    if is_rich_content(content):
        md = html_fragment_to_markdown(rich_fragment(content))
    else:
        md = content
    if md and not md.endswith("\n"):
        md += "\n"
    name = data["name"]
    stem = Path(name).stem if name.lower() != ".env" else ".env"
    return {
        "ok": True,
        "path": data["path"],
        "name": (stem or "笔记") + ".md",
        "content": md,
        "content_type": "text/markdown; charset=utf-8",
    }


# ---------------------------------------------------------------- 全部笔记备份（zip）
def backup_zip() -> tuple[bytes, str]:
    """把 notes 目录（含标签 / 历史版本 / 回收站）打包为 zip 字节；不写入磁盘。"""
    root = notes_root().resolve()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
            base = Path(dirpath)
            dirnames[:] = sorted(
                [d for d in dirnames if not Path(dirpath, d).is_symlink()],
                key=str.lower,
            )
            for fn in sorted(filenames, key=str.lower):
                p = base / fn
                if p.is_symlink() or not p.is_file() or fn.endswith(".tmp"):
                    continue
                rel = p.relative_to(root).as_posix()
                try:
                    zf.write(p, rel)
                except OSError:
                    continue
    name = "notes-backup-" + time.strftime("%Y%m%d-%H%M%S", time.localtime()) + ".zip"
    return buf.getvalue(), name


def export_note(rel_path) -> dict:
    """读取用于导出的笔记内容（与编辑器保存内容一致，UTF-8 文本）。"""
    data = read_note(rel_path)
    ext = data["ext"]
    content_type = "text/plain; charset=utf-8"
    if ext in (".md", ".markdown"):
        content_type = "text/markdown; charset=utf-8"
    elif ext == ".json":
        content_type = "application/json; charset=utf-8"
    elif ext in (".csv", ".tsv"):
        content_type = "text/csv; charset=utf-8"
    elif ext in (".html", ".htm"):
        content_type = "text/html; charset=utf-8"
    elif ext == ".xml":
        content_type = "application/xml; charset=utf-8"
    return {
        "ok": True,
        "path": data["path"],
        "name": data["name"],
        "ext": ext,
        "content": data["content"],
        "content_type": content_type,
    }


NOTE_EXPORT_CSS = """
body { margin: 0; padding: 28px 34px; background: #f4f6f5; color: #1f2d27;
       font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif; font-size: 15px; line-height: 1.75; }
.note-doc { max-width: 900px; margin: 0 auto; background: #ffffff; border: 1px solid #dfe7e2;
            border-radius: 12px; padding: 26px 34px; box-shadow: 0 2px 10px rgba(31, 45, 39, 0.06); }
.note-doc p { margin: 0 0 10px; white-space: pre-wrap; word-break: break-word; }
.note-doc b, .note-doc strong { font-weight: 700; }
.note-doc pre { margin: 0 0 12px; padding: 12px 14px; background: #f3f6f4; border: 1px solid #dfe7e2;
                border-radius: 8px; overflow-x: auto; white-space: pre-wrap; word-break: break-word;
                min-height: 18px;
                font-family: Consolas, "Cascadia Mono", "Courier New", monospace; font-size: 13.5px; line-height: 1.6; }
.note-doc pre code { font-family: inherit; background: transparent; }
.note-doc img { max-width: 100%; height: auto; border-radius: 6px; margin: 4px 0; vertical-align: baseline; }
.note-doc a { color: #087c40; text-decoration: underline; cursor: pointer; }
.note-doc pre.plain { background: transparent; border: 0; padding: 0; font-family: inherit; font-size: inherit; }
"""


def is_rich_content(content) -> bool:
    """判断笔记内容是否为三端富文本 HTML 片段（首行带 RICH_PREFIX 标记）。"""
    return isinstance(content, str) and content.lstrip("\ufeff \t\r\n").startswith(RICH_PREFIX)


def rich_fragment(content) -> str:
    """提取富文本正文片段；旧版纯文本内容转为转义后的段落。"""
    text = str(content or "")
    if is_rich_content(text):
        return text.lstrip("\ufeff \t\r\n")[len(RICH_PREFIX):].lstrip("\r\n")
    return '<pre class="plain">' + html.escape(text) + "</pre>"


_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_IMG_SRC_RE = re.compile(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)
_IMG_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}


def _embed_local_images(fragment: str, note_path: Path) -> str:
    """导出前把正文里指向本地图片（相对 notes 目录或 file://）的 <img> 内嵌为 data URI。

    编辑器中粘贴的图片本身就以 data URI 保存；这里额外兼容外部写入或旧笔记中的相对路径，
    保证导出的独立 HTML 移动到任意目录后图片仍可显示。
    """
    if not fragment or "<img" not in fragment.lower():
        return fragment
    root = notes_root().resolve()
    base_dir = note_path.resolve().parent

    def replace_tag(match):
        tag = match.group(0)
        sm = _IMG_SRC_RE.search(tag)
        if not sm:
            return tag
        raw = sm.group(1) if sm.group(1) is not None else (
            sm.group(2) if sm.group(2) is not None else (sm.group(3) or ""))
        src = html.unescape(raw).strip()
        if not src or src.lower().startswith(("data:", "http://", "https://", "//", "#")):
            return tag
        if src.lower().startswith("file:"):
            try:
                parsed = urllib.parse.urlparse(src)
                candidate = urllib.parse.unquote(parsed.path or "")
                if re.match(r"^/[A-Za-z]:", candidate):
                    candidate = candidate[1:]
                path = Path(candidate)
            except Exception:  # noqa: BLE001
                return tag
        else:
            rel = src.replace("\\", "/")
            if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
                return tag
            path = base_dir / rel.replace("/", os.sep)
        try:
            resolved = path.resolve()
            resolved.relative_to(root)
        except Exception:  # noqa: BLE001
            return tag
        if not resolved.is_file():
            return tag
        mime = _IMG_MIME.get(resolved.suffix.lower())
        if not mime:
            return tag
        try:
            data = resolved.read_bytes()
        except OSError:
            return tag
        if not data or len(data) > MAX_NOTE_BYTES:
            return tag
        uri = "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")
        return _IMG_SRC_RE.sub('src="' + uri + '"', tag, count=1)

    return _IMG_TAG_RE.sub(replace_tag, fragment)


def export_html_document(name, content, note_path: Path | None = None) -> str:
    """把笔记内容包装为可直接用浏览器打开的独立 HTML 文档（图片为内嵌 data URI）。"""
    title = html.escape(str(name or "笔记"))
    body = rich_fragment(content)
    if note_path is not None:
        try:
            body = _embed_local_images(body, Path(note_path))
        except Exception:  # noqa: BLE001
            pass
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>" + title + "</title>\n<style>" + NOTE_EXPORT_CSS + "</style>\n</head>\n<body>\n"
            "<article class=\"note-doc\">\n" + body + "\n</article>\n</body>\n</html>\n")


def export_html_note(rel_path) -> dict:
    """读取笔记并生成独立 HTML 导出文档（导出文件名扩展名改为 .html，本地图片统一内嵌 data URI）。"""
    abs_path, _rel, _ext = _note_path(rel_path)
    data = read_note(rel_path)
    name = data["name"]
    stem = Path(name).stem if name.lower() != ".env" else ".env"
    export_name = (stem or "笔记") + ".html"
    return {
        "ok": True,
        "path": data["path"],
        "name": export_name,
        "content": export_html_document(name, data["content"], abs_path),
        "content_type": "text/html; charset=utf-8",
    }


def open_directory() -> dict:
    """创建并在系统文件管理器中打开笔记根目录（<数据目录>/notes）。"""
    folder = notes_root()
    path = str(folder)
    try:
        if sys.platform == "win32":
            starter = getattr(os, "startfile", None)
            if starter is not None:
                starter(path)
            else:
                subprocess.Popen(["explorer.exe", path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("无法打开笔记目录：%s" % exc)
    return {"ok": True, "path": path}


def cleanup_tmp_files() -> int:
    """清理异常中断残留的笔记临时文件（*.tmp）；返回删除数量。"""
    removed = 0
    root = notes_root()
    try:
        for p in root.rglob("*.tmp"):
            if p.is_file():
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    return removed
