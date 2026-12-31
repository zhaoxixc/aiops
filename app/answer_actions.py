"""从工具结果与最终回答中提取结构化「内联操作」与「证据卡片」数据（SSE 事件扩展，三端共用）。

- tool_evidence(...)：为 tool_end 事件生成证据卡片（标题/摘要/实测条目/操作按钮）；
- build_actions(...)：为 final 事件生成回答内联按钮（打开路径、查看原图、复制命令、重新检测、创建快捷工具等）。
所有数据均为纯 JSON 结构，Web / Tk / 原生管理端可直接渲染。
"""
from __future__ import annotations

import base64
import os
import re
from pathlib import Path

from . import checks

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
MAX_VIEW_IMAGE_BYTES = 6 * 1024 * 1024

_CMD_LANGS = {"", "bash", "sh", "shell", "zsh", "powershell", "ps1", "ps", "cmd", "bat", "batch",
              "console", "text", "txt", "code"}
_CMD_START_RE = re.compile(
    r"^\s*(?:[A-Za-z]:\\[^>]*>\s*)?(?:powershell(?:\.exe)?|pwsh|cmd(?:\.exe)?|ipconfig|ping|tracert|nslookup|"
    r"sfc|dism|netsh|net\s|sc\s|reg\s|taskkill|tasklist|wmic|chkdsk|whoami|systeminfo|bcdedit|manage-bde|"
    r"vssadmin|pnputil|Get-[A-Za-z]+|Set-[A-Za-z]+|Test-[A-Za-z]+|Restart-[A-Za-z]+|Start-[A-Za-z]+|"
    r"Stop-[A-Za-z]+|Enable-[A-Za-z]+|Disable-[A-Za-z]+|Remove-[A-Za-z]+|New-[A-Za-z]+|Clear-[A-Za-z]+|"
    r"Repair-[A-Za-z]+|[a-z][\w.-]*\s+-{1,2}\w)",
    re.I,
)

_KEY_LABELS = {
    "Hostname": "主机名", "OS": "操作系统", "OSVersion": "系统版本", "Model": "型号", "Manufacturer": "厂商",
    "CpuName": "处理器", "CpuCores": "核心数", "CpuLogical": "逻辑处理器", "RamTotalGB": "内存总量(GB)",
    "RamUsedPct": "内存占用(%)", "FreeGB": "剩余(GB)", "FreePct": "剩余(%)", "Drive": "盘符", "Count": "数量",
    "TotalFiles": "文件数", "TotalGB": "合计(GB)", "SizeKB": "大小(KB)", "SizeMB": "大小(MB)",
    "ExitCode": "退出码", "TimedOut": "超时", "Error": "错误", "Output": "输出", "ListeningCount": "监听端口数",
    "Port": "端口", "PortOpen": "端口可连通", "PingOk": "Ping 成功", "Keyword": "关键字", "Name": "名称",
    "Status": "状态", "Size": "大小",
}


def _short(text, limit: int = 60) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def _resolve_local(raw) -> Path | None:
    text = str(raw or "").strip().strip('"').strip("'")
    if not text:
        return None
    try:
        p = Path(os.path.expandvars(os.path.expanduser(text)))
        return p.resolve()
    except Exception:  # noqa: BLE001
        return None


def _iter_code_blocks(markdown: str):
    lines = str(markdown or "").splitlines()
    i = 0
    n = len(lines)
    while i < n:
        s = lines[i].strip()
        if s.startswith("```"):
            lang = s[3:].strip().lower()
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            yield lang, "\n".join(buf).strip("\n")
        else:
            i += 1


def _looks_like_command(code: str) -> bool:
    for line in str(code or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        return bool(_CMD_START_RE.match(s))
    return False


def _extract_paths(text: str) -> list[str]:
    """从回答文本中提取 Windows 绝对路径（支持引号/反引号包裹的带空格路径）。"""
    found: list[str] = []
    s = str(text or "")
    for m in re.finditer(r"[`\"']([A-Za-z]:[\\/][^`\"'\r\n]{1,320})[`\"']", s):
        found.append(m.group(1).strip())
    for m in re.finditer(r"(?<![A-Za-z0-9:])([A-Za-z]:[\\/][^\s`\"'<>|*?\r\n，。；、）)\]}]{1,320})", s):
        found.append(m.group(1).strip())
    out: list[str] = []
    seen: set[str] = set()
    for raw in found:
        p = raw.rstrip(".,;:!?)）】」』。，；：、")
        if not p or p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


def _evidence_items(name: str, args: dict, data: dict, limit: int = 6) -> list[dict]:
    items: list[dict] = []

    def add(item, value):
        text = " ".join(str(value if value is not None else "").split())
        if not text or len(items) >= limit:
            return
        if len(text) > 120:
            text = text[:117] + "…"
        key = str(item)[:40]
        if any(it["item"] == key for it in items):
            return
        items.append({"item": key, "value": text})

    if not isinstance(data, dict):
        return items
    if name == "run_readonly_query":
        if args.get("command"):
            add("只读命令", _short(args.get("command"), 120))
        if data.get("ExitCode") is not None:
            add("退出码", data.get("ExitCode"))
        out = " ".join(str(data.get("Output") or "").split())
        if out:
            add("输出摘要", out[:120])
        if data.get("TimedOut"):
            add("状态", "查询超时")
        return items
    for k, v in data.items():
        if len(items) >= limit:
            break
        if str(k).lower() in ("ok", "done") or isinstance(v, (dict, list)):
            continue
        if v is None or v == "":
            continue
        if isinstance(v, bool):
            add(_KEY_LABELS.get(k, k), "是" if v else "否")
        elif isinstance(v, (int, float, str)):
            add(_KEY_LABELS.get(k, k), v)
    if len(items) < limit:
        for k, v in data.items():
            if len(items) >= limit:
                break
            if not isinstance(v, list) or not v:
                continue
            label = _KEY_LABELS.get(k, k)
            for ent in v[:3]:
                if len(items) >= limit:
                    break
                if isinstance(ent, dict):
                    bits = []
                    for ek, ev in ent.items():
                        if isinstance(ev, (dict, list)) or ev is None or ev == "":
                            continue
                        sv = str(ev)
                        if len(sv) > 50:
                            sv = sv[:47] + "…"
                        if len(bits) < 3:
                            bits.append(sv if not bits else "%s=%s" % (_KEY_LABELS.get(ek, ek), sv))
                    if bits:
                        add("%s · %s" % (label, bits[0][:24]), " · ".join(bits[1:]) or bits[0])
                elif isinstance(ent, (str, int, float, bool)):
                    add(label, ent)
    return items


def _dedupe_actions(actions: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen: set = set()
    for act in actions:
        key = (act.get("type"), act.get("text") or act.get("path") or act.get("module") or act.get("target") or "")
        if key in seen:
            continue
        seen.add(key)
        row = dict(act)
        row["id"] = "act%d" % (len(out) + 1)
        out.append(row)
    return out


def tool_evidence(name: str, label: str, args: dict, result, ok: bool, summary: str,
                  *, remote: bool = False) -> dict:
    """为 tool_end 生成证据卡片：{title, ok, summary, items:[{item,value}], actions:[...]}。"""
    args = args if isinstance(args, dict) else {}
    result = result if isinstance(result, dict) else {}
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    items: list[dict] = []
    if ok and data:
        items = _evidence_items(name, args, data)
    if name == "propose_fix" and ok:
        if args.get("title"):
            items.insert(0, {"item": "方案标题", "value": _short(args.get("title"), 100)})
        if args.get("commands"):
            items.append({"item": "修改指令", "value": _short(args.get("commands"), 120)})
    if not items:
        reason = result.get("error") or summary or ("完成" if ok else "失败")
        items = [{"item": "结果" if ok else "失败原因", "value": _short(reason, 120)}]
    actions: list[dict] = []
    cmd = str(args.get("command") or "").strip()
    if cmd:
        actions.append({"type": "copy_command", "label": "复制命令", "text": cmd, "title": _short(cmd, 80)})
    if name == "propose_fix" and str(args.get("commands") or "").strip():
        cmds = str(args.get("commands")).strip()
        actions.append({"type": "copy_command", "label": "复制修改命令", "text": cmds, "title": _short(cmds, 80)})
    if not remote:
        for key in ("path", "file_path", "directory", "dir", "target", "folder"):
            raw = str(args.get(key) or "").strip()
            if not raw:
                continue
            p = _resolve_local(raw)
            if p is not None and p.exists():
                actions.append({"type": "open_path", "label": "打开路径", "path": str(p), "title": str(p)})
                break
    actions = _dedupe_actions(actions)
    return {
        "title": str(label or name or "工具"),
        "ok": bool(ok),
        "summary": str(summary or ""),
        "items": items[:6],
        "actions": actions[:4],
    }


def _image_data_url(path: Path) -> str:
    try:
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTS:
            return ""
        if path.stat().st_size > MAX_VIEW_IMAGE_BYTES:
            return ""
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
                "bmp": "image/bmp", "webp": "image/webp"}.get(path.suffix.lower().lstrip("."), "image/png")
        payload = base64.b64encode(path.read_bytes()).decode("ascii")
        return "data:%s;base64,%s" % (mime, payload)
    except Exception:  # noqa: BLE001
        return ""


def build_actions(markdown: str, *, images: list | None = None, remote: bool = False,
                  limit: int = 10) -> list[dict]:
    """解析 AI 最终回答与工具图片，生成内联操作按钮列表。

    类型：copy_command（复制命令）、open_path（打开路径）、view_image（查看原图）、
    recheck（重新检测）、quick_tool（创建快捷工具）。
    """
    text = str(markdown or "")
    actions: list[dict] = []

    # 1) 代码块 -> 复制命令（命令类语言，或正文看起来是命令）
    for lang, code in _iter_code_blocks(text):
        body = code.strip()
        if not body:
            continue
        is_cmd_lang = lang in _CMD_LANGS and lang not in ("", "text", "txt", "code")
        if is_cmd_lang or (lang in _CMD_LANGS and _looks_like_command(body)):
            actions.append({"type": "copy_command", "label": "复制命令", "text": body, "title": _short(body, 80)})
            if sum(1 for a in actions if a["type"] == "copy_command") >= 4:
                break

    # 2) 本轮截图 / 读图 -> 查看原图
    for img in images or []:
        if not isinstance(img, dict):
            continue
        path = str(img.get("path") or img.get("source_path") or "").strip()
        data = str(img.get("data") or "")
        if not data and path:
            p = _resolve_local(path)
            data = _image_data_url(p) if p is not None else ""
        if not data and not path:
            continue
        name = str(img.get("name") or (Path(path).name if path else "图片") or "图片")
        actions.append({"type": "view_image", "label": "查看原图", "path": path, "data": data,
                        "name": name, "source": str(img.get("source") or "image")})
        if sum(1 for a in actions if a["type"] == "view_image") >= 3:
            break

    # 3) 回答中提到的本地路径（存在才添加；远程设备不打开本机路径）
    if not remote:
        seen_paths: set[str] = set()
        for raw in _extract_paths(text):
            p = _resolve_local(raw)
            if p is None or not p.exists():
                continue
            sp = str(p)
            if sp in seen_paths:
                continue
            seen_paths.add(sp)
            if p.suffix.lower() in IMAGE_EXTS and p.is_file():
                data = _image_data_url(p)
                if data:
                    actions.append({"type": "view_image", "label": "查看原图", "path": sp, "data": data,
                                    "name": p.name, "source": "image"})
                continue
            actions.append({"type": "open_path", "label": "打开路径", "path": sp, "title": sp})
            if sum(1 for a in actions if a["type"] == "open_path") >= 4:
                break

    # 4) 回答中提到体检模块 -> 重新检测
    for m in checks.CHECK_MODULES:
        hit = m["name"] in text or (("体检" in text or "健康度" in text) and m["id"] in text)
        if hit:
            actions.append({"type": "recheck", "label": "重新检测", "module": m["id"], "name": m["name"],
                            "title": "重新检测：" + m["name"]})
            if sum(1 for a in actions if a["type"] == "recheck") >= 2:
                break

    # 5) 创建快捷工具：优先本地路径（目录/文件），其次单行命令
    quick_count = 0
    for act in list(actions):
        if act.get("type") == "open_path" and quick_count < 1:
            p = Path(act["path"])
            nm = ("打开 " + (p.name or "目录")).strip()[:36]
            actions.append({"type": "quick_tool", "label": "创建快捷工具", "name": nm, "target": act["path"],
                            "kind": "path", "title": "添加到常用工具：" + str(p)})
            quick_count += 1
            break
    for act in list(actions):
        if act.get("type") == "copy_command" and quick_count < 2:
            first = next((ln.strip() for ln in str(act.get("text") or "").splitlines() if ln.strip()), "")
            if first and len(first) <= 200 and not first.startswith("#"):
                actions.append({"type": "quick_tool", "label": "创建快捷工具",
                                "name": ("命令：" + first)[:36], "target": first, "kind": "command",
                                "title": "添加到常用工具：" + first[:80]})
                quick_count += 1
            break

    return _dedupe_actions(actions)[:limit]
