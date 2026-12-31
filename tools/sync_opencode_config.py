#!/usr/bin/env python3
"""从 OpenCode 的全局配置中读取模型接入信息，并同步到「Windows AI助手」。

数据来源：%USERPROFILE%\\.config\\opencode\\opencode.json 中的 provider.<provider>.options
  - baseURL -> base_url
  - apiKey  -> api_key
  - models 里的某个模型 id -> model

用法：
  python tools/sync_opencode_config.py                                # 列出并同步默认（mucse / dsv41-flash）
  python tools/sync_opencode_config.py --provider mucse --model dsv41-flash
  python tools/sync_opencode_config.py --list                         # 仅列出 OpenCode 中配置的 provider / 模型
  python tools/sync_opencode_config.py --url http://127.0.0.1:8765   # 同时推送到正在运行的服务（不重启生效）
  python tools/sync_opencode_config.py --base-url ... --api-key ... --model ...   # 手动指定（不读 OpenCode 配置）

说明：同步只写本机 data/config.json，不会改动 OpenCode 自己的配置。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ITEXE_DATA_DIR") or (APP_ROOT / "data"))
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULT_PROVIDER = "mucse"
DEFAULT_MODEL = "dsv41-flash"
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 8192
DEFAULT_TIMEOUT = 240


def opencode_config_candidates() -> list[Path]:
    home = Path.home()
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config"))
    return [
        xdg / "opencode" / "opencode.json",
        xdg / "opencode" / "opencode.jsonc",
        xdg / "opencode" / "config.json",
    ]


def load_opencode_config() -> tuple[Path, dict]:
    for path in opencode_config_candidates():
        if path.is_file():
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            # 容错：极简 JSONC 处理（去掉整行 // 注释与尾逗号），不影响正常 JSON
            lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("//")]
            cleaned = "\n".join(lines)
            try:
                return path, json.loads(cleaned)
            except Exception:
                import re
                cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
                return path, json.loads(cleaned)
    raise FileNotFoundError("未找到 OpenCode 全局配置（~/.config/opencode/opencode.json）")


def mask(secret: str) -> str:
    secret = secret or ""
    if len(secret) <= 8:
        return "***" if secret else "(空)"
    return secret[:4] + "…" + secret[-4:]


def list_providers(cfg: dict) -> None:
    providers = cfg.get("provider") or cfg.get("providers") or {}
    print("OpenCode 配置中的 provider / 模型：")
    for pid, p in providers.items():
        options = p.get("options") or {}
        base = options.get("baseURL") or options.get("baseUrl") or ""
        key = options.get("apiKey") or ""
        models = list((p.get("models") or {}).keys())
        print(f"  - {pid}  baseURL={base}  apiKey={mask(key)}")
        for m in models:
            print(f"      · {m}")


def read_current_app_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build_llm_update(args, oc_cfg: dict | None) -> dict:
    if args.base_url:
        if not args.model:
            raise SystemExit("手动指定 --base-url 时必须同时提供 --model")
        return {
            "base_url": args.base_url.strip(),
            "api_key": (args.api_key or "").strip(),
            "model": args.model.strip(),
            "temperature": args.temperature,
            "max_tokens": args.max_tokens,
            "timeout": args.timeout,
        }
    if oc_cfg is None:
        raise SystemExit("未读取到 OpenCode 配置；可用 --base-url/--api-key/--model 手动指定")
    providers = oc_cfg.get("provider") or oc_cfg.get("providers") or {}
    pid = args.provider or DEFAULT_PROVIDER
    provider = providers.get(pid)
    if not provider:
        raise SystemExit(f"OpenCode 配置中没有 provider「{pid}」。可用 provider：{', '.join(providers.keys()) or '(无)'}")
    options = provider.get("options") or {}
    base_url = options.get("baseURL") or options.get("baseUrl") or ""
    api_key = options.get("apiKey") or ""
    models = provider.get("models") or {}
    model = args.model or DEFAULT_MODEL
    if model not in models and models:
        raise SystemExit(f"provider「{pid}」下没有模型「{model}」。可选：{', '.join(models.keys())}")
    if not base_url:
        raise SystemExit(f"provider「{pid}」未配置 baseURL")
    return {
        "base_url": base_url.strip(),
        "api_key": api_key.strip(),
        "model": model,
        "temperature": args.temperature,
        "max_tokens": args.max_tokens,
        "timeout": args.timeout,
    }


def save_local(llm: dict) -> dict:
    cfg = read_current_app_config()
    cfg.setdefault("llm", {})
    cfg["llm"].update(llm)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def push_to_service(url: str, llm: dict) -> dict:
    endpoint = url.rstrip("/") + "/api/config"
    body = json.dumps({"llm": llm}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(endpoint, data=body, method="PUT",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="把 OpenCode 当前模型配置同步到 Windows AI助手")
    parser.add_argument("--provider", default=None, help=f"OpenCode provider id（默认 {DEFAULT_PROVIDER}）")
    parser.add_argument("--model", default=None, help=f"模型 id（默认 {DEFAULT_MODEL}）")
    parser.add_argument("--list", action="store_true", help="仅列出 OpenCode 配置中的 provider / 模型")
    parser.add_argument("--url", default=None, help="运行中的 Windows AI助手服务地址，如 http://127.0.0.1:8765（同步后立即生效）")
    parser.add_argument("--base-url", default=None, help="手动指定 base_url")
    parser.add_argument("--api-key", default=None, help="手动指定 api_key")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    args = parser.parse_args()

    oc_path, oc_cfg = None, None
    try:
        oc_path, oc_cfg = load_opencode_config()
    except Exception as exc:  # noqa: BLE001
        print(f"[提示] 读取 OpenCode 配置失败：{exc}")

    if args.list:
        if oc_cfg is not None:
            print(f"配置文件：{oc_path}")
            list_providers(oc_cfg)
        sys.exit(0)

    llm = build_llm_update(args, oc_cfg)
    if oc_path:
        print(f"已读取 OpenCode 配置：{oc_path}")
    print(f"  provider 来源 : {args.provider or DEFAULT_PROVIDER}/{args.model or DEFAULT_MODEL}")
    print(f"  base_url      : {llm['base_url']}")
    print(f"  api_key       : {mask(llm['api_key'])}")
    print(f"  model         : {llm['model']}")
    print(f"  temperature   : {llm['temperature']}, max_tokens: {llm['max_tokens']}, timeout: {llm['timeout']}s")

    save_local(llm)
    print(f"已写入本机配置：{CONFIG_PATH}")
    if args.url:
        resp = push_to_service(args.url, llm)
        if not resp.get("ok"):
            raise SystemExit(f"推送到运行中服务失败：{resp}")
        print(f"已推送到运行中的服务：{args.url}（立即生效）")


if __name__ == "__main__":
    main()
