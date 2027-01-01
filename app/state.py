"""全局状态与持久化：模型配置、对话历史、报告条目、修复记录。"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import uuid
from typing import Any

from . import DEFAULT_USER_AGENT
from .secret import API_KEY_MASK, clear_secret_cache, is_protected, mask_key, protect_text, unprotect_text
from .util import DATA_DIR, file_signature, load_json, save_json, now_str, new_id

_lock = threading.RLock()

CONFIG_PATH = DATA_DIR / "config.json"
FIXES_PATH = DATA_DIR / "fixes.json"
HISTORY_PATH = DATA_DIR / "history.json"
HISTORY_IMAGES = DATA_DIR / "history_images"
_IMAGE_REF = "history-image:"
REPORT_PATH = DATA_DIR / "report.json"
# 当前对话的会话标识（用于模型网关的 prompt_cache_key / X-Session-Id 会话保持与提示词缓存）
SESSION_PATH = DATA_DIR / "session.json"
SCHEMA_PATH = DATA_DIR / "data_schema.json"
SCHEMA_VERSION = 3

DEFAULT_CONFIG: dict[str, Any] = {
    "llm": {
        "base_url": "",
        "api_key": "",
        "model": "deepseek-v4.1-flash-1214",
        "temperature": 0.2,
        "max_tokens": 3072,
        "timeout": 120,
        # 最大上下文窗口（输入 + 输出 token 总量，模型属性；用于在历史过长时自动裁剪最早对话）
        "context_window": 128000,
        # 推理强度（reasoning_effort）：空字符串 = 不传该参数（模型默认）
        # 可选：none / minimal / low / medium / high / xhigh / max
        "reasoning_effort": "",
        # 最大分析轮数：单次提问中模型最多连续调用工具的轮数；0 = 不限制（默认），可设 1~200
        "max_rounds": 0,
        # 请求模型接口时的 User-Agent 请求头（可自定义，避免显示 Python-urllib；留空恢复默认）
        "user_agent": DEFAULT_USER_AGENT,
    },
    # 已添加的模型配置列表（每项含 id、可选显示名 name 与完整 llm 字段）；llm 始终是当前启用模型的生效配置
    "models": [],
    "active_model_id": "",
    # 远程传输安全设置：allow_legacy_v2=false 时禁止回退到无传输加密的 v2 旧协议（最低接受 v3）
    "remote": {"allow_legacy_v2": True},
}

# 推理强度合法取值（空字符串表示不传参数，使用模型默认）
REASONING_EFFORTS = ("", "none", "minimal", "low", "medium", "high", "xhigh", "max")
MODEL_FIELDS = ("base_url", "api_key", "model", "temperature", "max_tokens", "timeout",
                "context_window", "reasoning_effort", "max_rounds", "user_agent")


# ---------------------------------------------------------------- config
def _merge_llm(base: dict, incoming: dict) -> dict:
    out = dict(base)
    if not isinstance(incoming, dict):
        return out
    for key in ("base_url", "api_key", "model"):
        if key in incoming and incoming[key] is not None:
            out[key] = str(incoming[key]).strip()
    if "temperature" in incoming:
        try:
            out["temperature"] = max(0.0, min(2.0, float(incoming["temperature"])))
        except (TypeError, ValueError):
            pass
    for key, lo, hi in (("max_tokens", 256, 32768), ("timeout", 10, 600),
                        ("context_window", 2048, 2000000), ("max_rounds", 0, 200)):
        if key in incoming:
            try:
                out[key] = max(lo, min(hi, int(float(incoming[key]))))
            except (TypeError, ValueError):
                pass
    if "reasoning_effort" in incoming:
        val = str(incoming.get("reasoning_effort") or "").strip().lower()
        out["reasoning_effort"] = val if val in REASONING_EFFORTS else ""
    if "user_agent" in incoming:
        # 去掉换行/控制字符，限制长度；留空恢复默认 UA（避免回落到 Python-urllib）
        val = re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", str(incoming.get("user_agent") or "")).strip()[:200]
        # 旧版默认 UA 自动升级为新默认，自定义 UA 原样保留：
        # - v1.0.0 更名前的 PC-Troubleshoot-Assistant/x.y.z
        # - 旧版本默认的 Windows-AI-Assistant/x.y.z（升级后自动更新为当前版本号）
        if re.fullmatch(r"(?:PC-Troubleshoot-Assistant|Windows-AI-Assistant)/\d+(?:\.\d+)*", val):
            val = ""
        out["user_agent"] = val or DEFAULT_USER_AGENT
    return out


def _clean_model_id(value) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[^A-Za-z0-9_.-]+", "", text)[:64]
    return text


def _clean_model_name(value) -> str:
    return re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:60]


def _normalize_profile(raw: dict, fallback_id: str = "") -> dict:
    """把单条模型配置归一化为完整结构（id、可选显示名 name + 全部 llm 字段）。"""
    data = raw if isinstance(raw, dict) else {}
    merged = _merge_llm(copy.deepcopy(DEFAULT_CONFIG["llm"]), data)
    profile_id = _clean_model_id(data.get("id")) or _clean_model_id(fallback_id) or new_id("mdl")
    return {"id": profile_id, "name": _clean_model_name(data.get("name")), **merged}


def _profile_llm(profile: dict) -> dict:
    return {key: copy.deepcopy(profile.get(key)) for key in MODEL_FIELDS}


def _normalize_models(raw_models, legacy_llm: dict, active_hint) -> tuple[list[dict], str]:
    models: list[dict] = []
    seen: set[str] = set()
    if isinstance(raw_models, list):
        for index, item in enumerate(raw_models):
            if not isinstance(item, dict):
                continue
            profile = _normalize_profile(item, f"model-{index + 1}")
            if profile["id"] in seen:
                profile["id"] = new_id("mdl")
            seen.add(profile["id"])
            models.append(profile)
    if not models:
        profile = _normalize_profile({"id": _clean_model_id(active_hint) or "default", **legacy_llm})
        models = [profile]
    ids = {item["id"] for item in models}
    active_id = _clean_model_id(active_hint)
    if active_id not in ids:
        active_id = models[0]["id"]
    return models, active_id


def _normalize_remote(raw) -> dict:
    """归一化远程传输安全设置（缺失/非法值回退默认：允许回退 v2）。"""
    src = raw if isinstance(raw, dict) else {}
    value = src.get("allow_legacy_v2", True)
    if isinstance(value, str):
        allowed = value.strip().lower() not in ("0", "false", "no", "off", "")
    else:
        allowed = bool(value)
    return {"allow_legacy_v2": allowed}


def _decrypt_config_raw(raw: dict) -> tuple[dict, bool]:
    """读取磁盘配置并把 DPAPI 密文还原为运行时明文；同时返回是否需要迁移加密。"""
    out = copy.deepcopy(raw) if isinstance(raw, dict) else {}
    need_migrate = False
    if isinstance(out.get("llm"), dict):
        key = str(out["llm"].get("api_key") or "")
        if key and not is_protected(key):
            need_migrate = True
        out["llm"]["api_key"] = unprotect_text(key)
    if isinstance(out.get("models"), list):
        for item in out["models"]:
            if not isinstance(item, dict):
                continue
            key = str(item.get("api_key") or "")
            if key and not is_protected(key):
                need_migrate = True
            item["api_key"] = unprotect_text(key)
    return out, need_migrate


def _encrypt_config_for_disk(result: dict) -> dict:
    """写入磁盘前把 API Key 用 Windows DPAPI 加密（models 与 llm 中的密钥都加密）。"""
    out = copy.deepcopy(result)
    if isinstance(out.get("llm"), dict):
        out["llm"]["api_key"] = protect_text(str(out["llm"].get("api_key") or ""))
    if isinstance(out.get("models"), list):
        for item in out["models"]:
            if isinstance(item, dict):
                item["api_key"] = protect_text(str(item.get("api_key") or ""))
    return out


def _save_config_unlocked(result: dict) -> None:
    save_json(CONFIG_PATH, _encrypt_config_for_disk(result))
    try:
        clear_secret_cache()
    except Exception:  # noqa: BLE001
        pass


def public_config(cfg: dict | None = None) -> dict:
    """返回给前端/HTTP 接口的安全配置：API Key 只返回固定掩码，不泄露真实值。"""
    src = copy.deepcopy(get_config() if cfg is None else cfg)
    if isinstance(src.get("llm"), dict):
        src["llm"]["api_key"] = mask_key(str(src["llm"].get("api_key") or ""))
        src["llm"]["api_key_set"] = bool(str(src["llm"].get("api_key") or ""))
    for item in src.get("models") or []:
        if isinstance(item, dict):
            raw_key = str(item.get("api_key") or "")
            item["api_key"] = mask_key(raw_key)
            item["api_key_set"] = bool(raw_key)
    return src


def resolve_llm_secret(llm: dict, model_id: str = "") -> dict:
    """把前端回传的掩码密钥解析为真实值（用于「测试连接」等不入库的临时调用）。

    传入 model_id 时优先取该模型已保存的密钥，否则回退到当前启用模型的密钥；空串表示本就不使用密钥。
    """
    out = copy.deepcopy(llm) if isinstance(llm, dict) else {}
    raw = str(out.get("api_key") or "")
    if raw == API_KEY_MASK:
        cfg = get_config()
        models = [m for m in (cfg.get("models") or []) if isinstance(m, dict)]
        wanted = str(model_id or "").strip()
        target = next((m for m in models if wanted and m.get("id") == wanted), None)
        if target is None:
            target = next((m for m in models if m.get("id") == cfg.get("active_model_id")), {})
        out["api_key"] = str(target.get("api_key") or "")
    return out


def _load_config_unlocked() -> dict:
    raw = load_json(CONFIG_PATH, None, quarantine=True)
    raw = raw if isinstance(raw, dict) else {}
    raw, need_migrate = _decrypt_config_raw(raw)
    legacy_llm = copy.deepcopy(DEFAULT_CONFIG["llm"])
    if isinstance(raw.get("llm"), dict):
        legacy_llm = _merge_llm(legacy_llm, raw["llm"])
    models, active_id = _normalize_models(raw.get("models"), legacy_llm, raw.get("active_model_id"))
    active = next((item for item in models if item["id"] == active_id), models[0])
    # 兼容旧配置/手工编辑：同时存在 models 与 llm 时，把 llm 中的字段覆盖到当前启用模型
    if isinstance(raw.get("models"), list) and isinstance(raw.get("llm"), dict):
        active.update(_merge_llm(_profile_llm(active), raw["llm"]))
    result = {"llm": _profile_llm(active), "models": models, "active_model_id": active["id"],
              "remote": _normalize_remote(raw.get("remote"))}
    if need_migrate:
        # 旧版明文 API Key 配置：读出后立即加密落盘一次
        _save_config_unlocked(result)
    return result


def get_config() -> dict:
    with _lock:
        return copy.deepcopy(_load_config_unlocked())


def update_config(incoming: dict) -> dict:
    """保存配置：兼容旧的 {"llm": {...}}，并支持多模型列表 + 切换当前启用模型。"""
    with _lock:
        cfg = _load_config_unlocked()
        body = incoming if isinstance(incoming, dict) else {}
        models = cfg["models"]
        active_id = cfg["active_model_id"]

        if isinstance(body.get("models"), list):
            existing_by_id = {str(m.get("id") or ""): m for m in cfg["models"] if isinstance(m, dict)}
            incoming_models: list[dict] = []
            seen: set[str] = set()
            for index, item in enumerate(body["models"]):
                if not isinstance(item, dict):
                    continue
                raw_item = dict(item)
                if str(raw_item.get("api_key") or "") == API_KEY_MASK:
                    prev = existing_by_id.get(str(raw_item.get("id") or "")) or existing_by_id.get(active_id) or {}
                    raw_item["api_key"] = str(prev.get("api_key") or "")
                profile = _normalize_profile(raw_item, f"model-{index + 1}")
                if profile["id"] in seen:
                    profile["id"] = new_id("mdl")
                seen.add(profile["id"])
                incoming_models.append(profile)
            if incoming_models:
                models = incoming_models

        ids = {item["id"] for item in models}
        requested = _clean_model_id(body.get("active_model_id"))
        if requested in ids:
            active_id = requested
        elif active_id not in ids:
            active_id = models[0]["id"]

        active = next(item for item in models if item["id"] == active_id)
        if isinstance(body.get("llm"), dict):
            llm_in = dict(body["llm"])
            if str(llm_in.get("api_key") or "") == API_KEY_MASK:
                llm_in["api_key"] = str(active.get("api_key") or "")
            active.update(_merge_llm(_profile_llm(active), llm_in))

        remote_cfg = _normalize_remote(cfg.get("remote"))
        if isinstance(body.get("remote"), dict):
            remote_cfg = _normalize_remote({**remote_cfg, **body["remote"]})

        result = {"llm": _profile_llm(active), "models": models, "active_model_id": active["id"],
                  "remote": remote_cfg}
        _save_config_unlocked(result)
        return copy.deepcopy(result)


def normalize_profile(raw: dict, fallback_id: str = "") -> dict:
    """供界面保存多模型配置时归一化单条记录。"""
    return _normalize_profile(raw, fallback_id)


# ---------------------------------------------------------------- history (OpenAI messages)
# v3.0.54：AI 诊断会话按主机独立——本机沿用 data/history.json 与 data/session.json，
# 每台远程主机各自保存 data/device_history/<hash>.json 与 data/device_sessions.json 中的会话标识。
DEVICE_HISTORY_DIR = DATA_DIR / "device_history"
DEVICE_SESSION_PATH = DATA_DIR / "device_sessions.json"
_history_cache: dict[str, list] = {}
_history_sig: dict[str, tuple | None] = {}
_display_cache: dict[str, tuple] = {}


def normalize_device_id(device_id: Any = None) -> str:
    """设备标识归一化：空值与 local 都指本机；其余为设备记录 id。"""
    did = str(device_id or "").strip()
    return did or "local"


def _device_history_path(device_id: Any = None):
    did = normalize_device_id(device_id)
    if did == "local":
        return HISTORY_PATH
    key = hashlib.sha256(did.encode("utf-8")).hexdigest()[:32]
    return DEVICE_HISTORY_DIR / f"{key}.json"


def _save_history_for(history: list, device_id: str) -> None:
    """保存指定设备的历史；本机保持单参数调用 _save_history_locked（兼容旧测试的包装器）。"""
    if device_id == "local":
        _save_history_locked(history)
    else:
        _save_history_locked(history, device_id)


def _history_file_sig(device_id: str = "local") -> tuple | None:
    return file_signature(_device_history_path(device_id))


def _history_read_locked(device_id: str = "local") -> list:
    did = normalize_device_id(device_id)
    sig = _history_file_sig(did)
    if did in _history_cache and sig == _history_sig.get(did):
        return _history_cache[did]
    path = _device_history_path(did)
    cache = None
    try:
        from . import storage
        cache = storage.load_history(path, sig)
    except Exception:  # noqa: BLE001
        cache = None
    if cache is None:
        raw = load_json(path, [], quarantine=True)
        cache = raw if isinstance(raw, list) else []
    _history_cache[did] = cache
    _history_sig[did] = sig
    return cache


def _save_history_locked(history: list, device_id: str = "local") -> None:
    """紧凑 JSON + 原子替换写入会话历史，并同步内存缓存，避免每次读取都重新解析大文件。"""
    did = normalize_device_id(device_id)
    path = _device_history_path(did)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(history, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(payload)
        os.replace(tmp, path)
        new_sig = _history_file_sig(did)
        try:
            from . import storage
            storage.save_history(path, list(history), new_sig)
        except Exception:  # noqa: BLE001
            pass
        _history_cache[did] = list(history)
        _history_sig[did] = new_sig
        _display_cache.pop(did, None)
    except Exception:
        _history_cache.pop(did, None)
        _history_sig.pop(did, None)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _transform_history_images(messages: list, hydrate: bool) -> list:
    """Separate image payloads from message metadata; restore them only for consumers that need them."""
    result = []
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            result.append(dict(message) if isinstance(message, dict) else message)
            continue
        parts = []
        for part in content:
            image = part.get("image_url") if isinstance(part, dict) and part.get("type") == "image_url" else None
            url = image.get("url") if isinstance(image, dict) else None
            if isinstance(url, str):
                if hydrate and url.startswith(_IMAGE_REF):
                    digest = url[len(_IMAGE_REF):]
                    if not re.fullmatch(r"[0-9a-f]{64}", digest):
                        raise ValueError("对话图片引用无效")
                    url = (HISTORY_IMAGES / (digest + ".url")).read_text(encoding="utf-8")
                elif not hydrate and url.startswith("data:image/"):
                    encoded = url.encode("utf-8")
                    digest = hashlib.sha256(encoded).hexdigest()
                    HISTORY_IMAGES.mkdir(parents=True, exist_ok=True)
                    path = HISTORY_IMAGES / (digest + ".url")
                    if not path.exists():
                        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
                        tmp.write_bytes(encoded)
                        os.replace(tmp, path)
                    url = _IMAGE_REF + digest
                part = {**part, "image_url": {**image, "url": url}}
            parts.append(part)
        result.append({**message, "content": parts})
    return result


def hydrate_history_images(messages: list) -> list:
    with _lock:
        return _transform_history_images(messages, hydrate=True)


def get_history(*, compact: bool = False, device_id: str = "local") -> list:
    with _lock:
        did = normalize_device_id(device_id)
        hist = _history_read_locked(did)
        if not hist:
            return []
        if not compact:
            return _transform_history_images(hist, hydrate=True)
        migrated = _transform_history_images(hist, hydrate=False)
        if migrated != hist:
            _save_history_for(migrated, did)
        return migrated


def set_history(messages: list, *, device_id: str = "local") -> list:
    with _lock:
        did = normalize_device_id(device_id)
        compact = _transform_history_images(messages, hydrate=False)
        sig = _history_file_sig(did)
        if did in _history_cache and sig is not None and sig == _history_sig.get(did) and compact == _history_cache[did]:
            return compact
        _save_history_for(compact, did)
        return compact


def _collect_history_image_refs(hist: list, refs: set[str]) -> None:
    for msg in hist:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            image = part.get("image_url")
            url = image.get("url") if isinstance(image, dict) else None
            if isinstance(url, str) and url.startswith(_IMAGE_REF):
                refs.add(url[len(_IMAGE_REF):])


def _all_history_refs() -> set[str]:
    """所有主机（本机 + 远程）对话历史引用的图片摘要，避免清空单台主机时误删其他主机仍在用的图片。"""
    refs: set[str] = set()
    raw_local = load_json(HISTORY_PATH, [], quarantine=True)
    if isinstance(raw_local, list):
        _collect_history_image_refs(raw_local, refs)
    try:
        paths = sorted(DEVICE_HISTORY_DIR.glob("*.json")) if DEVICE_HISTORY_DIR.exists() else []
    except OSError:
        paths = []
    for path in paths:
        raw = load_json(path, [], quarantine=True)
        if isinstance(raw, list):
            _collect_history_image_refs(raw, refs)
    return refs


def _prune_history_images(refs: set[str]) -> None:
    for path in HISTORY_IMAGES.glob("*.url"):
        if re.fullmatch(r"[0-9a-f]{64}\.url", path.name) and path.name[:-4] not in refs:
            path.unlink(missing_ok=True)


def reset_history(device_id: str = "local") -> None:
    """清空指定主机的 AI 对话历史并换新会话标识；只删除不再被任何主机引用的历史图片。"""
    with _lock:
        did = normalize_device_id(device_id)
        _save_history_for([], did)
        reset_session_id(did)
        _prune_history_images(_all_history_refs())


def remove_device_history(device_id: str) -> None:
    """删除设备时一并移除该主机的独立会话历史与会话标识（本机不受影响）。"""
    with _lock:
        did = normalize_device_id(device_id)
        if did == "local":
            return
        path = _device_history_path(did)
        _history_cache.pop(did, None)
        _history_sig.pop(did, None)
        _display_cache.pop(did, None)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            from . import storage
            storage.delete_history(path)
        except Exception:  # noqa: BLE001
            pass
        sessions = _device_sessions_read_locked()
        if did in sessions:
            sessions.pop(did, None)
            _device_sessions_write_locked(sessions)
        try:
            _prune_history_images(_all_history_refs())
        except OSError:
            pass


def cleanup_orphan_history_images(min_age_seconds: float = 60.0) -> dict:
    """清理不再被任何对话历史引用的 history_images 文件，返回清理数量与释放空间。"""
    import time as _time
    with _lock:
        refs = _all_history_refs()
    removed = 0
    freed = 0
    now = _time.time()
    try:
        paths = list(HISTORY_IMAGES.glob("*.url"))
    except OSError:
        paths = []
    for path in paths:
        if not re.fullmatch(r"[0-9a-f]{64}\.url", path.name):
            continue
        digest = path.name[:-4]
        if digest in refs:
            continue
        try:
            st = path.stat()
            if min_age_seconds > 0 and now - st.st_mtime < float(min_age_seconds):
                continue
            path.unlink(missing_ok=True)
            removed += 1
            freed += st.st_size
        except OSError:
            pass
    return {"removed": removed, "freed": freed}


# ---------------------------------------------------------------- conversation session id
def _new_session_id() -> str:
    """生成 32 位小写十六进制会话标识（兼容 prompt_cache_key 的 64 字符上限与常见 value_regex）。"""
    return uuid.uuid4().hex


def _device_sessions_read_locked() -> dict:
    raw = load_json(DEVICE_SESSION_PATH, {}, quarantine=True)
    return raw if isinstance(raw, dict) else {}


def _device_sessions_write_locked(sessions: dict) -> None:
    save_json(DEVICE_SESSION_PATH, sessions, compact=True)


def get_session_id(device_id: str = "local") -> str:
    """指定主机当前对话的会话标识：本机持久化在 data/session.json，远程主机持久化在 data/device_sessions.json。

    重启不变，清屏（reset_history）时换新。作为请求体的 prompt_cache_key 与请求头 X-Session-Id
    发送给模型网关，让网关把同一对话的请求固定到同一渠道（渠道亲和性 / 会话保持），从而复用上游提示词缓存。
    """
    did = normalize_device_id(device_id)
    with _lock:
        if did == "local":
            raw = load_json(SESSION_PATH, {}, quarantine=True)
            sid = str(raw.get("session_id") if isinstance(raw, dict) else "").strip().lower()
            if not re.fullmatch(r"[0-9a-f]{32}", sid):
                sid = _new_session_id()
                save_json(SESSION_PATH, {"session_id": sid}, compact=True)
            return sid
        sessions = _device_sessions_read_locked()
        sid = str(sessions.get(did) or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{32}", sid):
            sid = _new_session_id()
            sessions[did] = sid
            _device_sessions_write_locked(sessions)
        return sid


def reset_session_id(device_id: str = "local") -> str:
    """换一个新的会话标识（用于清屏 / 开启新对话），按主机独立。"""
    did = normalize_device_id(device_id)
    with _lock:
        sid = _new_session_id()
        if did == "local":
            save_json(SESSION_PATH, {"session_id": sid}, compact=True)
        else:
            sessions = _device_sessions_read_locked()
            sessions[did] = sid
            _device_sessions_write_locked(sessions)
        return sid


def _history_revision(hist: list) -> str:
    raw = json.dumps(hist, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _display_projection(did: str) -> dict:
    """按文件签名缓存对话展示投影（仅 user/assistant 文本），避免每次请求重复扫描大历史。"""
    sig = _history_file_sig(did)
    cached = _display_cache.get(did)
    if cached is not None and cached[0] == sig and sig is not None:
        return cached[1]
    hist = _history_read_locked(did)
    items: list[dict] = []
    total = 0
    for msg in hist:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        content = msg.get("content")
        text = ""
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            parts_text = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    parts_text.append(str(part.get("text") or ""))
            text = "\n".join(parts_text)
        text = text.strip()
        if not text or text.startswith("（系统提示：上面工具获取的图片如下"):
            continue
        total += 1
        if len(text) > 12000:
            text = text[:12000] + "\n…（内容过长，已截断）"
        items.append({"role": role, "text": text})
    data = {"items": items, "total": total, "revision": _history_revision(hist)}
    _display_cache[did] = (sig, data)
    return data


def get_display_history(limit: int = 200, device_id: str = "local", offset: int = 0) -> dict:
    """返回指定主机可在界面恢复展示的对话（仅用户/助手文本，不含工具消息与大段文档注入）。

    v3.0.58 增补：按文件签名缓存展示投影，返回 revision，并支持 offset 分页（从最新往前）。
    """
    did = normalize_device_id(device_id)
    try:
        max_n = max(1, min(1000, int(limit or 200)))
    except (TypeError, ValueError):
        max_n = 200
    try:
        off = max(0, int(offset or 0))
    except (TypeError, ValueError):
        off = 0
    with _lock:
        data = _display_projection(did)
        items = data["items"]
        total = data["total"]
        end = len(items) - off
        if end <= 0:
            page: list[dict] = []
            start = 0
        else:
            start = max(0, end - max_n)
            page = [dict(item) for item in items[start:end]]
        truncated = total > len(page) or off > 0
        return {"messages": page, "total": total, "truncated": truncated,
                "revision": data["revision"], "offset": off, "limit": max_n,
                "has_more": start > 0 if end > 0 else False}


# ---------------------------------------------------------------- report entries
_report_cache: list | None = None
_report_sig: tuple | None = None


def _report_file_sig() -> tuple | None:
    return file_signature(REPORT_PATH)


def _report_read_locked() -> list:
    global _report_cache, _report_sig
    sig = _report_file_sig()
    if _report_cache is not None and sig == _report_sig:
        return _report_cache
    raw = load_json(REPORT_PATH, [], quarantine=True)
    cache = raw if isinstance(raw, list) else []
    _report_cache = cache
    _report_sig = sig
    return cache


def _save_report_locked(entries: list) -> None:
    global _report_cache, _report_sig
    save_json(REPORT_PATH, entries, compact=True)
    _report_cache = list(entries)
    _report_sig = _report_file_sig()


def get_report_entries() -> list:
    with _lock:
        return list(_report_read_locked())


def add_report_entry(entry: dict) -> None:
    with _lock:
        data = list(_report_read_locked())
        entry = dict(entry)
        entry.setdefault("time", now_str())
        entry.setdefault("id", new_id("rep"))
        # v3.0.49：给每条报告记录打上当前诊断会话标识，供「仅导出当前会话」精确过滤
        # v3.0.54：按记录所属主机取对应主机的会话标识，避免远程主机的报告混入本机会话
        if "session_id" not in entry:
            did = normalize_device_id(entry.get("device_id")) if entry.get("device_id") else "local"
            entry["session_id"] = get_session_id(did)
        data.append(entry)
        _save_report_locked(data)


def reset_report() -> None:
    with _lock:
        _save_report_locked([])


def clear_report_entries(device_id: str = "", device_label: str = "", since: str = "", until: str = "") -> int:
    """按设备/时间范围清理累计报告记录；全部参数为空时清空全部。返回移除条数。"""
    with _lock:
        data = list(_report_read_locked())
        did = str(device_id or "").strip()
        label = str(device_label or "").strip()
        since_s = str(since or "").strip()
        until_s = str(until or "").strip()
        if not did and not label and not since_s and not until_s:
            _save_report_locked([])
            return len(data)

        def _entry_label(e: dict) -> str:
            if e.get("kind") == "check":
                info = ((e.get("result") or {}).get("device") or {})
                if info.get("remote") and info.get("name"):
                    return str(info.get("name"))
                return str(e.get("device") or info.get("name") or "本机")
            return str(e.get("device") or "本机")

        def _entry_time(e: dict) -> str:
            if e.get("kind") == "check":
                return str((e.get("result") or {}).get("generated_at") or e.get("time") or "")
            return str(e.get("time") or "")

        kept = []
        removed = 0
        for e in data:
            if not isinstance(e, dict):
                removed += 1
                continue
            e_did = str(e.get("device_id") or ("local" if _entry_label(e) == "本机" else "")).strip()
            e_label = _entry_label(e)
            matched = True
            if did:
                matched = bool(e_did == did or (did == "local" and e_label == "本机"))
            elif label:
                matched = e_label == label or (label == "本机" and e_label == "本机")
            if matched and since_s:
                matched = _entry_time(e) >= since_s
            if matched and until_s:
                matched = _entry_time(e) <= until_s
            if matched:
                removed += 1
            else:
                kept.append(e)
        if removed:
            _save_report_locked(kept)
        return removed


# ---------------------------------------------------------------- fixes & operations
_fixes_cache: list | None = None
_fixes_sig: tuple | None = None
_fixes_rev_sig: tuple | None = None
_fixes_rev: str = ""


def _fixes_file_sig() -> tuple | None:
    return file_signature(FIXES_PATH)


def _fixes_revision_of(fixes: list) -> str:
    raw = json.dumps(fixes, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _fixes_read_locked() -> list:
    global _fixes_cache, _fixes_sig
    sig = _fixes_file_sig()
    if _fixes_cache is not None and sig == _fixes_sig:
        return _fixes_cache
    cache = None
    try:
        from . import storage
        cache = storage.load_fixes(FIXES_PATH, sig)
    except Exception:  # noqa: BLE001
        cache = None
    if cache is None:
        raw = load_json(FIXES_PATH, [], quarantine=True)
        cache = raw if isinstance(raw, list) else []
    _fixes_cache = cache
    _fixes_sig = sig
    return cache


def _save_fixes_locked(fixes: list) -> None:
    global _fixes_cache, _fixes_sig, _fixes_rev_sig, _fixes_rev
    save_json(FIXES_PATH, fixes, compact=True)
    new_sig = _fixes_file_sig()
    try:
        from . import storage
        storage.save_fixes(fixes, new_sig)
    except Exception:  # noqa: BLE001
        pass
    _fixes_cache = list(fixes)
    _fixes_sig = new_sig
    _fixes_rev_sig = None
    _fixes_rev = ""


def fixes_revision(fixes: list | None = None) -> str:
    """操作记录内容修订号（16 位十六进制）；文件未变时复用缓存，供 /api/fixes?since= 条件轮询。"""
    global _fixes_rev_sig, _fixes_rev
    with _lock:
        if fixes is not None:
            return _fixes_revision_of(fixes)
        items = _fixes_read_locked()
        sig = _fixes_sig
        if _fixes_rev_sig is not None and sig is not None and _fixes_rev_sig == sig and _fixes_rev:
            return _fixes_rev
        rev = _fixes_revision_of(items)
        _fixes_rev_sig = sig
        _fixes_rev = rev
        return rev


def load_fixes() -> list:
    with _lock:
        return list(_fixes_read_locked())


def save_fixes(fixes: list) -> None:
    with _lock:
        _save_fixes_locked(fixes)


def get_fix(fix_id: str) -> dict | None:
    with _lock:
        for f in _fixes_read_locked():
            if isinstance(f, dict) and f.get("id") == fix_id:
                return f
        return None


def update_fix(fix_id: str, patch: dict) -> dict | None:
    with _lock:
        fixes = list(_fixes_read_locked())
        for f in fixes:
            if isinstance(f, dict) and f.get("id") == fix_id:
                f.update(patch)
                _save_fixes_locked(fixes)
                return f
        return None


def mutate_fixes(mutator):
    """原子读改写修复记录：mutator(fixes) 返回 (new_list_or_None, result)；
    new_list 不为 None 时写回，整个过程与 update_fix 共用同一把锁，避免清理时覆盖并发完成状态。"""
    with _lock:
        fixes = list(_fixes_read_locked())
        new_list, result = mutator(fixes)
        if new_list is not None:
            _save_fixes_locked(new_list)
        return result


def reset_caches() -> None:
    """清空各数据文件的内存缓存（数据备份还原后调用，确保重新读取磁盘）。"""
    global _report_cache, _report_sig, _fixes_cache, _fixes_sig, _fixes_rev_sig, _fixes_rev
    with _lock:
        _history_cache.clear()
        _history_sig.clear()
        _display_cache.clear()
        _report_cache = None
        _report_sig = None
        _fixes_cache = None
        _fixes_sig = None
        _fixes_rev_sig = None
        _fixes_rev = ""


def _normalize_data_file(path, expected_type) -> str:
    """把类型不正确的 JSON 数据文件规范化为期望的空容器；类型正确返回空字符串。"""
    raw = load_json(path, None, quarantine=True)
    if raw is None:
        return ""
    if isinstance(raw, expected_type):
        return ""
    save_json(path, expected_type(), compact=True)
    return f"{type(raw).__name__}->{expected_type.__name__}"


def _migrate_v1_to_v2() -> dict:
    """schema v2：规范化顶层数据文件类型（列表 / 对象），避免损坏类型导致后续读写崩溃；不删除未知字段。"""
    normalized: dict[str, str] = {}
    for name, expected in (
        ("config.json", dict), ("devices.json", list), ("fixes.json", list), ("history.json", list),
        ("report.json", list), ("ui_state.json", dict), ("device_sessions.json", dict),
        ("quick_tools.json", list), ("ssh_connections.json", list), ("session.json", dict),
    ):
        kind = _normalize_data_file(DATA_DIR / name, expected)
        if kind:
            normalized[name] = kind
    # 各远程主机独立历史文件必须是消息列表
    try:
        paths = sorted(DEVICE_HISTORY_DIR.glob("*.json")) if DEVICE_HISTORY_DIR.exists() else []
    except OSError:
        paths = []
    for path in paths:
        kind = _normalize_data_file(path, list)
        if kind:
            normalized["device_history/" + path.name] = kind
    return {"normalized": normalized}


def _migrate_v2_to_v3() -> dict:
    """schema v3：把操作记录 / 按主机历史 / 审计日志导入 SQLite 索引（data/itexe.db）。"""
    from . import storage
    return storage.migrate_to_sqlite()


_MIGRATIONS = {2: _migrate_v1_to_v2, 3: _migrate_v2_to_v3}


def ensure_schema() -> dict:
    """维护数据目录 schema 版本并按顺序执行迁移：迁移前自动创建数据备份并记录迁移历史。"""
    with _lock:
        raw = load_json(SCHEMA_PATH, {}, quarantine=True)
        info = raw if isinstance(raw, dict) else {}
        try:
            current = int(info.get("version") or 0)
        except (TypeError, ValueError):
            current = 0
        if current >= SCHEMA_VERSION:
            return dict(info)
        backup_name = ""
        if current > 0:
            try:
                from . import data_backup
                backup_name = str(data_backup.create_backup(label=f"schema-v{current}").get("name") or "")
            except Exception:  # noqa: BLE001
                backup_name = ""
        applied: list[dict] = []
        for version in range(current + 1, SCHEMA_VERSION + 1):
            fn = _MIGRATIONS.get(version)
            if fn is None:
                applied.append({"version": version, "at": now_str(), "detail": {}})
                continue
            try:
                detail = fn() or {}
            except Exception as exc:  # noqa: BLE001
                detail = {"error": str(exc)[:200]}
            applied.append({"version": version, "at": now_str(), "detail": detail})
        history = info.get("migration_history") if isinstance(info.get("migration_history"), list) else []
        info = {
            **info, "version": SCHEMA_VERSION, "updated_at": now_str(),
            "migrated_from": current if current < SCHEMA_VERSION else int(info.get("migrated_from") or 0),
            "backup": backup_name or str(info.get("backup") or ""),
            "migration_history": (history + applied)[-20:],
        }
        save_json(SCHEMA_PATH, info, compact=True)
        reset_caches()
        return dict(info)
